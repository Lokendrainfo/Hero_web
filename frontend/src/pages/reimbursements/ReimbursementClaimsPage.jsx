import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  LucidePlus,
  LucideRefreshCw,
  LucideDownload,
  LucideEye,
  LucideEdit,
  LucideTrash2,
  LucideUpload,
  LucideFileText,
  LucideChevronLeft,
  LucideChevronRight,
  LucideX,
  LucideAlertCircle,
  LucideCheckCircle2,
  LucideHistory,
} from 'lucide-react';
import '../../styles/components.css';
import { reimbursementService } from '../../services/reimbursementService';
import { useToast } from '../../context/ToastContext';
import { NetInfraSessionBar } from './NetInfraSessionBar';

const STATUS_COLORS = {
  DRAFT: { bg: '#f1f5f9', color: '#475569', border: '#cbd5e1' },
  SUBMITTED: { bg: '#eff6ff', color: '#1d4ed8', border: '#bfdbfe' },
  PENDING: { bg: '#fefce8', color: '#a16207', border: '#fde047' },
  IN_PROGRESS: { bg: '#eff6ff', color: '#1d4ed8', border: '#bfdbfe' },
  APPROVED: { bg: '#ecfdf5', color: '#047857', border: '#a7f3d0' },
  PAID: { bg: '#ecfdf5', color: '#065f46', border: '#6ee7b7' },
  REJECTED: { bg: '#fef2f2', color: '#b91c1c', border: '#fecaca' },
  RETURNED: { bg: '#fff7ed', color: '#c2410c', border: '#fed7aa' },
};

const toCodeFallback = (str) =>
  String(str || '')
    .trim()
    .toUpperCase()
    .replace(/[^A-Z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '');

const formatMoney = (val) => {
  const num = Number(val || 0);
  return `₹${num.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
};

const computeClaimTotal = (claim) => {
  if (!claim) return 0;
  if (claim.totalAmount !== undefined && claim.totalAmount !== null) return Number(claim.totalAmount);
  if (claim.claimTotal !== undefined && claim.claimTotal !== null) return Number(claim.claimTotal);
  const payments = Array.isArray(claim.payments) ? claim.payments : [];
  return payments.reduce((sum, p) => sum + Number(p.amount || 0) + Number(p.gstAmount || 0), 0);
};

const EMPTY_PAYMENT_ROW = () => ({
  amount: '',
  gstPercent: 18,
  gstAmount: 0,
  remarks: '',
});

const EMPTY_FORM = () => ({
  category: '',
  subCategory: '',
  categoryCode: '',
  subCategoryCode: '',
  frequency: '',
  circleId: '',
  circleName: '',
  districtId: '',
  districtName: '',
  blockId: '',
  blockName: '',
  gpId: '',
  gpName: '',
  claimPeriodFrom: '',
  claimPeriodTo: '',
  description: '',
  payments: [EMPTY_PAYMENT_ROW()],
  files: {
    documents: [],
    paymentDocuments: [[]],
    paymentPdfs: [[]],
    approval: [],
    supporting: [],
  },
});

const REIMBURSEMENT_CATEGORY_TABS = [
  { label: 'Connectivity Charges', code: 'CONNECTIVITY_CHARGES' },
  { label: 'EB Connection Charges', code: 'EB_CONNECTION_CHARGES' },
  { label: 'Energy Charges', code: 'ENERGY_CHARGES' },
  { label: 'QA Charges', code: 'QA_CHARGES' },
  { label: 'Rent', code: 'RENT' },
  { label: 'ROW Charges', code: 'ROW_CHARGES' },
];

export const ReimbursementClaimsPage = ({ mode = 'billing' }) => {
  const isStatusView = mode === 'status';
  const { showToast } = useToast();

  const [claims, setClaims] = useState([]);
  const [pageInfo, setPageInfo] = useState({ currentPage: 0, pageSize: 20, totalElements: 0, totalPages: 0 });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  // Catalog, masters & locations
  const [catalog, setCatalog] = useState({ items: [], qaProducts: [], beneficiaries: [] });
  const [categoriesMaster, setCategoriesMaster] = useState([]);
  const [subCategoriesMaster, setSubCategoriesMaster] = useState([]);
  const [geo, setGeo] = useState({ circles: [], districts: [], blocks: [], gps: [] });

  // Filters matching Postman collection
  const [page, setPage] = useState(0);
  const [size, setSize] = useState(20);
  const [activeCategoryTab, setActiveCategoryTab] = useState(REIMBURSEMENT_CATEGORY_TABS[0]);
  const [filterCategoryCode, setFilterCategoryCode] = useState(isStatusView ? '' : REIMBURSEMENT_CATEGORY_TABS[0].code);
  const [filterSubCategoryCode, setFilterSubCategoryCode] = useState('');
  const [filterStatus, setFilterStatus] = useState('');

  useEffect(() => {
    setPage(0);
    if (isStatusView) {
      setFilterCategoryCode('');
    } else {
      setActiveCategoryTab(REIMBURSEMENT_CATEGORY_TABS[0]);
      setFilterCategoryCode(REIMBURSEMENT_CATEGORY_TABS[0].code);
    }
  }, [isStatusView]);

  // Modals
  const [formOpen, setFormOpen] = useState(false);
  const [editingClaimId, setEditingClaimId] = useState(null);
  const [formState, setFormState] = useState(EMPTY_FORM);
  const [submitting, setSubmitting] = useState(false);
  const [uploadingSlot, setUploadingSlot] = useState('');

  // Paid earlier state
  const [paidEarlier, setPaidEarlier] = useState([]);
  const [paidEarlierLoading, setPaidEarlierLoading] = useState(false);

  // Detail modal
  const [detailClaim, setDetailClaim] = useState(null);
  const [detailLoading, setDetailLoading] = useState(false);

  const loadMetadata = useCallback(async () => {
    try {
      const [catRes, catsRes, subsRes, geoRes] = await Promise.allSettled([
        reimbursementService.getCatalog(),
        reimbursementService.listMasters('categories', { includeInactive: false }),
        reimbursementService.listMasters('sub-categories', { includeInactive: false }),
        reimbursementService.getLocationsHierarchy(),
      ]);
      if (catRes.status === 'fulfilled') {
        const d = catRes.value?.data || {};
        setCatalog({
          items: Array.isArray(d.items) ? d.items : [],
          qaProducts: Array.isArray(d.qaProducts) ? d.qaProducts : [],
          beneficiaries: Array.isArray(d.beneficiaries) ? d.beneficiaries : [],
        });
      }
      if (catsRes.status === 'fulfilled') {
        const d = catsRes.value?.data;
        setCategoriesMaster(Array.isArray(d) ? d : d?.content || []);
      }
      if (subsRes.status === 'fulfilled') {
        const d = subsRes.value?.data;
        setSubCategoriesMaster(Array.isArray(d) ? d : d?.content || []);
      }
      if (geoRes.status === 'fulfilled') {
        const d = geoRes.value?.data || {};
        setGeo({
          circles: Array.isArray(d.circles) ? d.circles : [],
          districts: Array.isArray(d.districts) ? d.districts : [],
          blocks: Array.isArray(d.blocks) ? d.blocks : [],
          gps: Array.isArray(d.gps) ? d.gps : [],
        });
      }
    } catch {
      // handled per request
    }
  }, []);

  const loadClaims = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const res = await reimbursementService.listClaims({
        page,
        size,
        categoryCode: filterCategoryCode,
        subCategoryCode: filterSubCategoryCode,
        status: filterStatus,
      });
      const data = res?.data;
      const list = Array.isArray(data) ? data : data?.content || [];
      setClaims(list);
      setPageInfo({
        currentPage: data?.currentPage ?? page,
        pageSize: data?.pageSize ?? size,
        totalElements: data?.totalElements ?? list.length,
        totalPages: data?.totalPages ?? (list.length ? 1 : 0),
      });
    } catch (err) {
      const msg = err?.message || 'Failed to fetch reimbursement claims from NetInfra.';
      setError(msg);
      setClaims([]);
    } finally {
      setLoading(false);
    }
  }, [page, size, filterCategoryCode, filterSubCategoryCode, filterStatus]);

  useEffect(() => {
    loadMetadata();
  }, [loadMetadata]);

  useEffect(() => {
    loadClaims();
  }, [loadClaims]);

  const categoryOptions = useMemo(() => {
    const byName = new Map();
    categoriesMaster.forEach((c) => {
      if (c?.name) {
        byName.set(c.name, { name: c.name, code: c.code || c.data?.code || toCodeFallback(c.name), id: c.id || '' });
      }
    });
    catalog.items.forEach((it) => {
      if (it?.category && !byName.has(it.category)) {
        byName.set(it.category, { name: it.category, code: it.categoryCode || toCodeFallback(it.category), id: '' });
      }
    });
    return Array.from(byName.values());
  }, [catalog.items, categoriesMaster]);

  const subCategoryOptions = useMemo(() => {
    if (!formState.category) return [];
    const items = catalog.items.filter((it) => it.category === formState.category);
    return items.map((it) => {
      const m = subCategoriesMaster.find((sc) => sc.name === it.subCategory);
      const code = it.subCategoryCode || m?.code || m?.data?.code || toCodeFallback(`${it.category}_${it.subCategory}`);
      return {
        ...it,
        code,
        id: m?.id || '',
      };
    });
  }, [catalog.items, subCategoriesMaster, formState.category]);

  const activeCatalogRule = useMemo(() => {
    return (
      subCategoryOptions.find((sc) => sc.subCategory === formState.subCategory) ||
      catalog.items.find(
        (it) => it.category === formState.category && it.subCategory === formState.subCategory,
      ) ||
      null
    );
  }, [subCategoryOptions, catalog.items, formState.category, formState.subCategory]);

  const filteredDistricts = useMemo(() => {
    if (!formState.circleId) return geo.districts;
    return geo.districts.filter(
      (d) =>
        String(d.circleId || '').toUpperCase() === String(formState.circleId).toUpperCase() ||
        String(d.circleName || '').toUpperCase() === String(formState.circleName).toUpperCase(),
    );
  }, [geo.districts, formState.circleId, formState.circleName]);

  const filteredBlocks = useMemo(() => {
    if (!formState.districtId && !formState.circleId) return geo.blocks;
    return geo.blocks.filter((b) => {
      const matchCircle =
        !formState.circleId ||
        String(b.circleId || '').toUpperCase() === String(formState.circleId).toUpperCase();
      const matchDistrict =
        !formState.districtId ||
        String(b.districtId || '').toUpperCase() === String(formState.districtId).toUpperCase();
      return matchCircle && matchDistrict;
    });
  }, [geo.blocks, formState.circleId, formState.districtId]);

  const fetchPaidEarlier = useCallback(async () => {
    if (!formState.category || !formState.subCategory) {
      setPaidEarlier([]);
      return;
    }
    setPaidEarlierLoading(true);
    try {
      const params = {
        category: formState.category,
        categoryCode: formState.categoryCode,
        subCategory: formState.subCategory,
        subCategoryCode: formState.subCategoryCode,
        excludeId: editingClaimId || '',
      };
      if (formState.circleId) params.circleId = formState.circleId;
      if (formState.blockId) params.blockId = formState.blockId;
      if (formState.claimPeriodFrom) params.claimPeriodFrom = formState.claimPeriodFrom;
      if (formState.claimPeriodTo) params.claimPeriodTo = formState.claimPeriodTo;

      const res = await reimbursementService.getPaidEarlier(params);
      const list = Array.isArray(res?.data) ? res.data : res?.data?.content || [];
      setPaidEarlier(list);
    } catch {
      setPaidEarlier([]);
    } finally {
      setPaidEarlierLoading(false);
    }
  }, [
    formState.category,
    formState.categoryCode,
    formState.subCategory,
    formState.subCategoryCode,
    formState.circleId,
    formState.blockId,
    formState.claimPeriodFrom,
    formState.claimPeriodTo,
    editingClaimId,
  ]);

  useEffect(() => {
    if (formOpen && formState.category && formState.subCategory) {
      fetchPaidEarlier();
    }
  }, [formOpen, fetchPaidEarlier, formState.category, formState.subCategory]);

  const openCreateModal = () => {
    setEditingClaimId(null);
    const base = EMPTY_FORM();
    if (!isStatusView && activeCategoryTab) {
      const catName = activeCategoryTab.label;
      const matchingSubs = catalog.items.filter(
        (it) => it.category === catName || it.categoryCode === activeCategoryTab.code,
      );
      const firstSub = matchingSubs[0];
      const subM = firstSub ? subCategoriesMaster.find((s) => s.name === firstSub.subCategory) : null;
      base.category = firstSub?.category || catName;
      base.categoryCode = activeCategoryTab.code;
      base.subCategory = firstSub?.subCategory || '';
      base.subCategoryCode = firstSub?.subCategoryCode || subM?.code || subM?.data?.code || (firstSub ? toCodeFallback(`${base.category}_${firstSub.subCategory}`) : '');
      base.frequency = firstSub?.frequencies?.[0]?.value || '';
    }
    setFormState(base);
    setPaidEarlier([]);
    setFormOpen(true);
  };

  const openEditModal = async (claim) => {
    try {
      const res = await reimbursementService.getClaim(claim.id);
      const c = res?.data || claim;
      setEditingClaimId(c.id);
      setFormState({
        category: c.category || '',
        subCategory: c.subCategory || '',
        categoryCode: c.categoryCode || toCodeFallback(c.category),
        subCategoryCode: c.subCategoryCode || toCodeFallback(c.subCategory),
        frequency: c.frequency || '',
        circleId: c.circleId || c.circleName || '',
        circleName: c.circleName || c.circleId || '',
        districtId: c.districtId || c.districtName || '',
        districtName: c.districtName || c.districtId || '',
        blockId: c.blockId || c.blockName || '',
        blockName: c.blockName || c.blockId || '',
        gpId: c.gpId || '',
        gpName: c.gpName || '',
        claimPeriodFrom: c.claimPeriodFrom ? String(c.claimPeriodFrom).slice(0, 10) : '',
        claimPeriodTo: c.claimPeriodTo ? String(c.claimPeriodTo).slice(0, 10) : '',
        description: c.description || '',
        payments:
          Array.isArray(c.payments) && c.payments.length > 0
            ? c.payments.map((p) => ({
                amount: p.amount ?? '',
                gstPercent: p.gstPercent ?? 18,
                gstAmount: p.gstAmount ?? 0,
                remarks: p.remarks || '',
              }))
            : [EMPTY_PAYMENT_ROW()],
        files: {
          documents: c.files?.documents || [],
          paymentDocuments: c.files?.paymentDocuments || [[]],
          paymentPdfs: c.files?.paymentPdfs || [[]],
          approval: c.files?.approval || [],
          supporting: c.files?.supporting || [],
        },
      });
      setFormOpen(true);
    } catch (err) {
      showToast(err?.message || 'Failed to load claim details for editing.', 'error');
    }
  };

  const handleCategoryChange = (catName) => {
    const catObj = categoryOptions.find((c) => c.name === catName);
    const matchingSubs = catalog.items.filter((it) => it.category === catName);
    const firstSub = matchingSubs[0];
    const firstFreq = firstSub?.frequencies?.[0]?.value || '';
    const subM = firstSub ? subCategoriesMaster.find((s) => s.name === firstSub.subCategory) : null;

    setFormState((prev) => ({
      ...prev,
      category: catName,
      categoryCode: catObj?.code || toCodeFallback(catName),
      subCategory: firstSub?.subCategory || '',
      subCategoryCode: subM?.code || subM?.data?.code || toCodeFallback(firstSub ? `${catName}_${firstSub.subCategory}` : ''),
      frequency: firstFreq,
    }));
  };

  const handleSubCategoryChange = (subName) => {
    const rule = subCategoryOptions.find((s) => s.subCategory === subName);
    setFormState((prev) => ({
      ...prev,
      subCategory: subName,
      subCategoryCode: rule?.code || toCodeFallback(`${prev.category}_${subName}`),
      frequency: rule?.frequencies?.[0]?.value || prev.frequency || '',
    }));
  };

  const handlePaymentFieldChange = (idx, field, value) => {
    setFormState((prev) => {
      const next = [...prev.payments];
      const row = { ...next[idx], [field]: value };
      if (field === 'amount' || field === 'gstPercent') {
        const amt = Number(field === 'amount' ? value : row.amount) || 0;
        const pct = Number(field === 'gstPercent' ? value : row.gstPercent) || 0;
        row.gstAmount = Math.round(amt * (pct / 100) * 100) / 100;
      }
      next[idx] = row;
      return { ...prev, payments: next };
    });
  };

  const addPaymentRow = () => {
    setFormState((prev) => ({
      ...prev,
      payments: [...prev.payments, EMPTY_PAYMENT_ROW()],
      files: {
        ...prev.files,
        paymentDocuments: [...(prev.files.paymentDocuments || []), []],
        paymentPdfs: [...(prev.files.paymentPdfs || []), []],
      },
    }));
  };

  const removePaymentRow = (idx) => {
    setFormState((prev) => {
      if (prev.payments.length <= 1) return prev;
      return {
        ...prev,
        payments: prev.payments.filter((_, i) => i !== idx),
        files: {
          ...prev.files,
          paymentDocuments: (prev.files.paymentDocuments || []).filter((_, i) => i !== idx),
          paymentPdfs: (prev.files.paymentPdfs || []).filter((_, i) => i !== idx),
        },
      };
    });
  };

  const handleFileUpload = async (slot, fileList, rowIdx = null) => {
    if (!fileList || fileList.length === 0) return;
    setUploadingSlot(rowIdx !== null ? `${slot}_${rowIdx}` : slot);
    try {
      const uploadedPaths = [];
      for (const file of Array.from(fileList)) {
        const res = await reimbursementService.uploadClaimFile(file);
        uploadedPaths.push(res.path);
      }
      setFormState((prev) => {
        const files = { ...prev.files };
        if (rowIdx !== null && (slot === 'paymentDocuments' || slot === 'paymentPdfs')) {
          const arr = [...(files[slot] || [])];
          while (arr.length <= rowIdx) arr.push([]);
          arr[rowIdx] = [...(arr[rowIdx] || []), ...uploadedPaths];
          files[slot] = arr;
        } else {
          files[slot] = [...(files[slot] || []), ...uploadedPaths];
        }
        return { ...prev, files };
      });
      showToast(`Uploaded ${uploadedPaths.length} document(s).`, 'success');
    } catch (err) {
      showToast(err?.message || 'Document upload failed.', 'error');
    } finally {
      setUploadingSlot('');
    }
  };

  const handleSaveClaim = async (isDraft) => {
    if (!formState.category || !formState.subCategory || !formState.frequency) {
      showToast('Category, Sub-Category, and Billing Frequency are required.', 'error');
      return;
    }
    const payload = {
      category: formState.category,
      subCategory: formState.subCategory,
      categoryCode: formState.categoryCode || toCodeFallback(formState.category),
      subCategoryCode: formState.subCategoryCode || toCodeFallback(`${formState.category}_${formState.subCategory}`),
      frequency: formState.frequency,
      circleId: formState.circleId || formState.circleName || '',
      circleName: formState.circleName || formState.circleId || '',
      districtId: formState.districtId || formState.districtName || '',
      districtName: formState.districtName || formState.districtId || '',
      blockId: formState.blockId || formState.blockName || '',
      blockName: formState.blockName || formState.blockId || '',
      gpId: formState.gpId || null,
      gpName: formState.gpName || null,
      claimPeriodFrom: formState.claimPeriodFrom || null,
      claimPeriodTo: formState.claimPeriodTo || null,
      payments: formState.payments.map((p) => ({
        amount: Number(p.amount) || 0,
        gstPercent: Number(p.gstPercent) || 0,
        gstAmount: Number(p.gstAmount) || 0,
        remarks: p.remarks || '',
      })),
      files: {
        documents: formState.files.documents || [],
        paymentDocuments:
          (formState.files.paymentDocuments || []).length === formState.payments.length
            ? formState.files.paymentDocuments
            : formState.payments.map((_, i) => formState.files.paymentDocuments?.[i] || []),
        paymentPdfs:
          (formState.files.paymentPdfs || []).length === formState.payments.length
            ? formState.files.paymentPdfs
            : formState.payments.map((_, i) => formState.files.paymentPdfs?.[i] || []),
        approval: formState.files.approval || [],
        supporting: formState.files.supporting || [],
      },
      description: formState.description || '',
      draft: Boolean(isDraft),
    };

    setSubmitting(true);
    try {
      if (editingClaimId) {
        await reimbursementService.updateClaim(editingClaimId, payload);
        showToast(isDraft ? 'Draft claim updated.' : 'Claim updated and submitted.', 'success');
      } else {
        await reimbursementService.createClaim(payload);
        showToast(isDraft ? 'Reimbursement draft created.' : 'Reimbursement claim submitted.', 'success');
      }
      setFormOpen(false);
      loadClaims();
    } catch (err) {
      showToast(err?.message || 'Failed to save reimbursement claim.', 'error');
    } finally {
      setSubmitting(false);
    }
  };

  const handleDeleteDraft = async (claim) => {
    if (!window.confirm(`Delete claim ${claim.claimNo || claim.id}? This deletes the caller's draft on NetInfra.`)) {
      return;
    }
    try {
      await reimbursementService.deleteClaim(claim.id);
      showToast('Draft claim deleted.', 'success');
      loadClaims();
    } catch (err) {
      showToast(err?.message || 'Failed to delete claim.', 'error');
    }
  };

  const handleViewClaim = async (claim) => {
    setDetailLoading(true);
    setDetailClaim(claim);
    try {
      const res = await reimbursementService.getClaim(claim.id);
      if (res?.data) setDetailClaim(res.data);
    } catch (err) {
      showToast(err?.message || 'Failed to fetch full claim details.', 'error');
    } finally {
      setDetailLoading(false);
    }
  };

  const handleOpenDocument = async (claimId, kind, idx) => {
    try {
      const res = await reimbursementService.getDocumentUrl(claimId, kind, idx);
      const url = res?.data?.url || res?.data?.signedUrl || res?.data;
      if (typeof url === 'string' && url.startsWith('http')) {
        window.open(url, '_blank', 'noopener,noreferrer');
      } else {
        showToast('Signed URL unavailable for this document.', 'info');
      }
    } catch (err) {
      showToast(err?.message || 'Unable to fetch document URL.', 'error');
    }
  };

  const handleCombinedPdf = async (claimId) => {
    try {
      await reimbursementService.downloadCombinedDocuments(claimId);
    } catch (err) {
      showToast(err?.message || 'Combined PDF not available for this claim.', 'error');
    }
  };

  const handleExportExcel = async () => {
    try {
      await reimbursementService.exportClaims({
        categoryCode: filterCategoryCode,
        subCategoryCode: filterSubCategoryCode,
        status: filterStatus,
      });
    } catch (err) {
      showToast(err?.message || 'Failed to export reimbursement claims.', 'error');
    }
  };

  const kpiSummary = useMemo(() => {
    const totalAmount = claims.reduce((sum, c) => sum + computeClaimTotal(c), 0);
    const drafts = claims.filter((c) => String(c.status || '').toUpperCase() === 'DRAFT').length;
    const paid = claims.filter((c) => String(c.status || '').toUpperCase() === 'PAID').length;
    return {
      totalCount: pageInfo.totalElements || claims.length,
      drafts,
      paid,
      totalAmount,
    };
  }, [claims, pageInfo.totalElements]);

  return (
    <div className="page-container">
      <div className="page-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: '1rem', marginBottom: '1rem' }}>
        <div>
          <h1 className="page-title">{isStatusView ? 'Billing — Status' : 'Billing — Reimbursement'}</h1>
          <p className="page-subtitle">
            {isStatusView
              ? 'Track claim status progression across NetInfra Billing (`/api/reimbursements`)'
              : 'Create, manage, and submit reimbursement claims (`/api/reimbursements`, `/api/billing/reimbursement/catalog`)'}
          </p>
        </div>
        <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
          <button type="button" className="btn-secondary" onClick={loadClaims} style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
            <LucideRefreshCw size={15} /> Refresh
          </button>
          <button type="button" className="btn-secondary" onClick={handleExportExcel} style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
            <LucideDownload size={15} /> Export Excel
          </button>
          <button type="button" className="btn-primary" onClick={openCreateModal} style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
            <LucidePlus size={16} /> New Claim
          </button>
        </div>
      </div>

      <NetInfraSessionBar onSessionChange={() => { loadMetadata(); loadClaims(); }} />

      {/* 6 Reimbursement Category Navigation Tabs */}
      {!isStatusView && (
        <div
          role="tablist"
          aria-label="Reimbursement categories"
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: '1.75rem',
            borderBottom: '1px solid #e2e8f0',
            background: '#ffffff',
            padding: '0 1rem',
            marginBottom: '1rem',
            borderRadius: '8px 8px 0 0',
            overflowX: 'auto',
            whiteSpace: 'nowrap',
          }}
        >
          {REIMBURSEMENT_CATEGORY_TABS.map((tab) => {
            const isActive = activeCategoryTab?.code === tab.code;
            return (
              <button
                key={tab.code}
                type="button"
                role="tab"
                aria-selected={isActive}
                onClick={() => {
                  setActiveCategoryTab(tab);
                  setFilterCategoryCode(tab.code);
                  setFilterSubCategoryCode('');
                  setPage(0);
                }}
                style={{
                  background: 'transparent',
                  border: 'none',
                  borderBottom: isActive ? '2px solid #0f172a' : '2px solid transparent',
                  padding: '0.8rem 0.15rem',
                  fontSize: '0.875rem',
                  fontWeight: isActive ? 600 : 500,
                  color: isActive ? '#0f172a' : '#64748b',
                  cursor: 'pointer',
                  transition: 'color 0.15s ease, border-color 0.15s ease',
                  flexShrink: 0,
                }}
              >
                {tab.label}
              </button>
            );
          })}
        </div>
      )}

      {/* KPI Strip */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(190px, 1fr))', gap: '0.85rem', marginBottom: '1rem' }}>
        <div className="card" style={{ padding: '0.9rem 1rem' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>TOTAL CLAIMS</div>
          <div style={{ fontSize: '1.45rem', fontWeight: 700, marginTop: '0.2rem' }}>{kpiSummary.totalCount}</div>
        </div>
        <div className="card" style={{ padding: '0.9rem 1rem' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>PAGE DRAFTS</div>
          <div style={{ fontSize: '1.45rem', fontWeight: 700, marginTop: '0.2rem', color: '#475569' }}>{kpiSummary.drafts}</div>
        </div>
        <div className="card" style={{ padding: '0.9rem 1rem' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>PAGE PAID</div>
          <div style={{ fontSize: '1.45rem', fontWeight: 700, marginTop: '0.2rem', color: '#059669' }}>{kpiSummary.paid}</div>
        </div>
        <div className="card" style={{ padding: '0.9rem 1rem' }}>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>PAGE CLAIM VALUE</div>
          <div style={{ fontSize: '1.45rem', fontWeight: 700, marginTop: '0.2rem', color: 'var(--primary)' }}>{formatMoney(kpiSummary.totalAmount)}</div>
        </div>
      </div>

      {/* Filter Bar */}
      <div className="card" style={{ padding: '0.9rem 1rem', marginBottom: '1rem', display: 'flex', gap: '0.75rem', flexWrap: 'wrap', alignItems: 'flex-end' }}>
        {isStatusView && (
          <div style={{ minWidth: '180px', flex: '1 1 180px' }}>
            <label className="form-label" style={{ fontSize: '0.75rem' }}>Category Filter (`filters[categoryCode]`)</label>
            <select
              className="form-input"
              value={filterCategoryCode}
              onChange={(e) => { setFilterCategoryCode(e.target.value); setPage(0); }}
            >
              <option value="">All Categories</option>
              {categoryOptions.map((c) => (
                <option key={c.code} value={c.code}>{c.name} ({c.code})</option>
              ))}
            </select>
          </div>
        )}

        <div style={{ minWidth: '180px', flex: '1 1 180px' }}>
          <label className="form-label" style={{ fontSize: '0.75rem' }}>Sub-Category Code</label>
          <input
            type="text"
            className="form-input"
            value={filterSubCategoryCode}
            onChange={(e) => { setFilterSubCategoryCode(e.target.value); setPage(0); }}
            placeholder="e.g. RENT_SNOC"
          />
        </div>

        <div style={{ minWidth: '160px', flex: '1 1 160px' }}>
          <label className="form-label" style={{ fontSize: '0.75rem' }}>Status (`filters[status]`)</label>
          <select
            className="form-input"
            value={filterStatus}
            onChange={(e) => { setFilterStatus(e.target.value); setPage(0); }}
          >
            <option value="">All Statuses</option>
            <option value="DRAFT">DRAFT</option>
            <option value="SUBMITTED">SUBMITTED</option>
            <option value="PENDING">PENDING</option>
            <option value="APPROVED">APPROVED</option>
            <option value="PAID">PAID</option>
            <option value="RETURNED">RETURNED</option>
            <option value="REJECTED">REJECTED</option>
          </select>
        </div>

        <div>
          <button
            type="button"
            className="btn-secondary"
            onClick={() => {
              if (isStatusView) {
                setFilterCategoryCode('');
              } else if (activeCategoryTab) {
                setFilterCategoryCode(activeCategoryTab.code);
              }
              setFilterSubCategoryCode('');
              setFilterStatus('');
              setPage(0);
            }}
          >
            Reset
          </button>
        </div>
      </div>

      {/* Error State */}
      {error && (
        <div className="card" style={{ padding: '0.85rem 1rem', marginBottom: '1rem', borderColor: '#fecaca', background: '#fef2f2', color: '#991b1b', display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
          <LucideAlertCircle size={18} />
          <span>{error}</span>
        </div>
      )}

      {/* Claims Table */}
      <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
        <div style={{ overflowX: 'auto' }}>
          <table className="data-table" style={{ width: '100%' }}>
            <thead>
              <tr>
                <th>Claim ID</th>
                <th>Category / Sub-Category</th>
                <th>Frequency</th>
                <th>Location (Circle / District / Block)</th>
                <th>Period</th>
                <th style={{ textAlign: 'right' }}>Total Amount</th>
                <th>Status</th>
                <th style={{ textAlign: 'right' }}>Actions</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr>
                  <td colSpan={8} style={{ textAlign: 'center', padding: '2rem', color: 'var(--text-muted)' }}>
                    Loading reimbursement claims from NetInfra...
                  </td>
                </tr>
              ) : claims.length === 0 ? (
                <tr>
                  <td colSpan={8} style={{ textAlign: 'center', padding: '2.25rem', color: 'var(--text-muted)' }}>
                    No reimbursement claims found for the selected filters. Click &ldquo;New Claim&rdquo; to create a draft or submit a claim.
                  </td>
                </tr>
              ) : (
                claims.map((claim) => {
                  const st = String(claim.status || 'DRAFT').toUpperCase();
                  const badge = STATUS_COLORS[st] || STATUS_COLORS.PENDING;
                  const canEdit = st === 'DRAFT' || st === 'RETURNED';
                  const canDelete = st === 'DRAFT';

                  return (
                    <tr key={claim.id}>
                      <td>
                        <div style={{ fontWeight: 700, fontSize: '0.84rem' }}>{claim.claimNumber || claim.claimNo || claim.id}</div>
                        <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>
                          {claim.createdAt ? String(claim.createdAt).slice(0, 10) : ''}
                        </div>
                      </td>
                      <td>
                        <div style={{ fontWeight: 600 }}>{claim.category || claim.categoryCode}</div>
                        <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>{claim.subCategory || claim.subCategoryCode}</div>
                      </td>
                      <td>{claim.frequency || '—'}</td>
                      <td>
                        <div>{claim.circleName || claim.circleId || '—'}</div>
                        <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>
                          {[claim.districtName || claim.districtId, claim.blockName || claim.blockId].filter(Boolean).join(' / ') || 'Circle Level'}
                        </div>
                      </td>
                      <td style={{ fontSize: '0.8rem' }}>
                        {claim.claimPeriodFrom || claim.claimPeriodTo
                          ? `${String(claim.claimPeriodFrom || '').slice(0, 10)} → ${String(claim.claimPeriodTo || '').slice(0, 10)}`
                          : 'One-Time / N/A'}
                      </td>
                      <td style={{ textAlign: 'right', fontWeight: 700 }}>{formatMoney(computeClaimTotal(claim))}</td>
                      <td>
                        <span
                          style={{
                            display: 'inline-block',
                            padding: '0.2rem 0.55rem',
                            borderRadius: '999px',
                            fontSize: '0.72rem',
                            fontWeight: 700,
                            background: badge.bg,
                            color: badge.color,
                            border: `1px solid ${badge.border}`,
                          }}
                        >
                          {st}
                        </span>
                        {claim.currentStep && (
                          <div style={{ fontSize: '0.7rem', color: 'var(--text-muted)', marginTop: '2px' }}>
                            At: {claim.currentStep}
                          </div>
                        )}
                      </td>
                      <td style={{ textAlign: 'right' }}>
                        <div style={{ display: 'inline-flex', gap: '0.3rem' }}>
                          <button type="button" className="btn-secondary" style={{ padding: '4px 8px' }} title="View Details" onClick={() => handleViewClaim(claim)}>
                            <LucideEye size={14} />
                          </button>
                          {canEdit && (
                            <button type="button" className="btn-secondary" style={{ padding: '4px 8px' }} title="Edit Claim" onClick={() => openEditModal(claim)}>
                              <LucideEdit size={14} />
                            </button>
                          )}
                          {canDelete && (
                            <button type="button" className="btn-secondary" style={{ padding: '4px 8px', color: '#dc2626' }} title="Delete Draft" onClick={() => handleDeleteDraft(claim)}>
                              <LucideTrash2 size={14} />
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

        {/* Pagination */}
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '0.75rem 1rem', borderTop: '1px solid var(--border)' }}>
          <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
            Page {pageInfo.currentPage + 1} of {Math.max(1, pageInfo.totalPages)} ({pageInfo.totalElements} claims)
          </div>
          <div style={{ display: 'flex', gap: '0.4rem', alignItems: 'center' }}>
            <select
              className="form-input"
              style={{ width: 'auto', padding: '4px 8px', fontSize: '0.8rem' }}
              value={size}
              onChange={(e) => { setSize(Number(e.target.value)); setPage(0); }}
            >
              <option value={10}>10 / page</option>
              <option value={20}>20 / page</option>
              <option value={50}>50 / page</option>
            </select>
            <button type="button" className="btn-secondary" disabled={page <= 0} onClick={() => setPage((p) => Math.max(0, p - 1))}>
              <LucideChevronLeft size={15} />
            </button>
            <button type="button" className="btn-secondary" disabled={page + 1 >= pageInfo.totalPages} onClick={() => setPage((p) => p + 1)}>
              <LucideChevronRight size={15} />
            </button>
          </div>
        </div>
      </div>

      {/* Create / Edit Claim Modal */}
      {formOpen && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(15, 23, 42, 0.6)',
            zIndex: 1000,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            padding: '1rem',
          }}
        >
          <div className="card" style={{ width: '100%', maxWidth: '920px', maxHeight: '92vh', overflowY: 'auto', padding: '1.35rem' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem' }}>
              <div>
                <h2 style={{ margin: 0, fontSize: '1.15rem', fontWeight: 700 }}>
                  {editingClaimId ? 'Edit Reimbursement Claim' : 'Create Reimbursement Claim'}
                </h2>
                <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
                  Rules, billing frequencies, location level, and required documents load automatically from NetInfra Catalog.
                </div>
              </div>
              <button type="button" className="btn-secondary" onClick={() => setFormOpen(false)} style={{ padding: '5px' }}>
                <LucideX size={18} />
              </button>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '0.85rem', marginBottom: '1rem' }}>
              <div>
                <label className="form-label">Category *</label>
                <select className="form-input" value={formState.category} onChange={(e) => handleCategoryChange(e.target.value)}>
                  <option value="">Select Category</option>
                  {categoryOptions.map((c) => (
                    <option key={c.name} value={c.name}>{c.name}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="form-label">Sub-Category *</label>
                <select className="form-input" value={formState.subCategory} onChange={(e) => handleSubCategoryChange(e.target.value)} disabled={!formState.category}>
                  <option value="">Select Sub-Category</option>
                  {subCategoryOptions.map((sc) => (
                    <option key={sc.subCategory} value={sc.subCategory}>{sc.subCategory}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="form-label">Billing Frequency *</label>
                <select
                  className="form-input"
                  value={formState.frequency}
                  onChange={(e) => setFormState((prev) => ({ ...prev, frequency: e.target.value }))}
                >
                  <option value="">Select Frequency</option>
                  {(activeCatalogRule?.frequencies || [
                    { value: 'ONE_TIME', label: 'One time' },
                    { value: 'MONTHLY', label: 'Monthly' },
                    { value: 'QUARTERLY', label: 'Quarterly' },
                    { value: 'YEARLY', label: 'Yearly' },
                  ]).map((f) => (
                    <option key={f.value} value={f.value}>{f.label || f.value}</option>
                  ))}
                </select>
              </div>
            </div>

            {/* Catalog Rule Summary Strip */}
            {activeCatalogRule && (
              <div style={{ background: '#f8fafc', border: '1px solid var(--border)', borderRadius: '8px', padding: '0.75rem', marginBottom: '1rem', fontSize: '0.8rem' }}>
                <div style={{ display: 'flex', gap: '1.25rem', flexWrap: 'wrap', marginBottom: '0.35rem' }}>
                  <span><strong>Type:</strong> {activeCatalogRule.type || '—'}</span>
                  <span><strong>Location Level:</strong> {activeCatalogRule.level || '—'}</span>
                  <span><strong>Category Code:</strong> {formState.categoryCode}</span>
                  <span><strong>Sub-Category Code:</strong> {formState.subCategoryCode}</span>
                </div>
                {activeCatalogRule.initiatorDocuments?.length > 0 && (
                  <div>
                    <strong>Initiator Documents Required:</strong> {activeCatalogRule.initiatorDocuments.join(', ')}
                  </div>
                )}
              </div>
            )}

            {/* Geography Fields */}
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(190px, 1fr))', gap: '0.85rem', marginBottom: '1rem' }}>
              <div>
                <label className="form-label">Circle</label>
                <select
                  className="form-input"
                  value={formState.circleId}
                  onChange={(e) => {
                    const val = e.target.value;
                    const cObj = geo.circles.find((c) => c.id === val);
                    setFormState((prev) => ({
                      ...prev,
                      circleId: val,
                      circleName: cObj?.name || val,
                      districtId: '',
                      districtName: '',
                      blockId: '',
                      blockName: '',
                    }));
                  }}
                >
                  <option value="">Select Circle</option>
                  {geo.circles.map((c) => (
                    <option key={c.id} value={c.id}>{c.name}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="form-label">District</label>
                <select
                  className="form-input"
                  value={formState.districtId}
                  onChange={(e) => {
                    const val = e.target.value;
                    const dObj = geo.districts.find((d) => d.id === val);
                    setFormState((prev) => ({
                      ...prev,
                      districtId: val,
                      districtName: dObj?.name || val,
                      blockId: '',
                      blockName: '',
                    }));
                  }}
                >
                  <option value="">Select District</option>
                  {filteredDistricts.map((d) => (
                    <option key={`${d.circleId}_${d.id}`} value={d.id}>{d.name}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="form-label">Block</label>
                <select
                  className="form-input"
                  value={formState.blockId}
                  onChange={(e) => {
                    const val = e.target.value;
                    const bObj = filteredBlocks.find((b) => b.id === val);
                    setFormState((prev) => ({
                      ...prev,
                      blockId: val,
                      blockName: bObj?.name || val,
                    }));
                  }}
                >
                  <option value="">Select Block</option>
                  {filteredBlocks.map((b) => (
                    <option key={`${b.districtId}_${b.id}`} value={b.id}>{b.name} ({b.id})</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="form-label">Period From</label>
                <input
                  type="date"
                  className="form-input"
                  value={formState.claimPeriodFrom}
                  onChange={(e) => setFormState((prev) => ({ ...prev, claimPeriodFrom: e.target.value }))}
                />
              </div>
              <div>
                <label className="form-label">Period To</label>
                <input
                  type="date"
                  className="form-input"
                  value={formState.claimPeriodTo}
                  onChange={(e) => setFormState((prev) => ({ ...prev, claimPeriodTo: e.target.value }))}
                />
              </div>
            </div>

            {/* Paid Earlier Panel */}
            {(paidEarlierLoading || paidEarlier.length > 0) && (
              <div style={{ background: '#fffbeb', border: '1px solid #fde68a', borderRadius: '8px', padding: '0.7rem 0.9rem', marginBottom: '1rem', fontSize: '0.8rem' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', fontWeight: 700, color: '#92400e', marginBottom: '0.35rem' }}>
                  <LucideHistory size={15} />
                  <span>Paid / Claimed Earlier ({paidEarlierLoading ? 'checking...' : `${paidEarlier.length} record(s)`})</span>
                </div>
                {paidEarlier.slice(0, 5).map((item, idx) => (
                  <div key={item.id || idx} style={{ color: '#78350f' }}>
                    • {item.claimNumber || item.id} — {item.claimPeriodFrom} to {item.claimPeriodTo} — {formatMoney(computeClaimTotal(item))} ({item.status})
                  </div>
                ))}
              </div>
            )}

            {/* Payment Entries */}
            <div style={{ marginBottom: '1rem' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem' }}>
                <label className="form-label" style={{ margin: 0 }}>Claim Line Items / Payments *</label>
                <button type="button" className="btn-secondary" style={{ fontSize: '0.78rem', padding: '4px 10px' }} onClick={addPaymentRow}>
                  + Add Line
                </button>
              </div>
              {formState.payments.map((row, idx) => (
                <div
                  key={idx}
                  style={{
                    border: '1px solid var(--border)',
                    borderRadius: '8px',
                    padding: '0.75rem',
                    marginBottom: '0.6rem',
                    display: 'grid',
                    gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))',
                    gap: '0.65rem',
                    alignItems: 'end',
                  }}
                >
                  <div>
                    <label className="form-label" style={{ fontSize: '0.74rem' }}>Amount (Basic) *</label>
                    <input
                      type="number"
                      step="0.01"
                      className="form-input"
                      value={row.amount}
                      onChange={(e) => handlePaymentFieldChange(idx, 'amount', e.target.value)}
                      placeholder="1000"
                    />
                  </div>
                  <div>
                    <label className="form-label" style={{ fontSize: '0.74rem' }}>GST %</label>
                    <input
                      type="number"
                      step="0.01"
                      className="form-input"
                      value={row.gstPercent}
                      onChange={(e) => handlePaymentFieldChange(idx, 'gstPercent', e.target.value)}
                    />
                  </div>
                  <div>
                    <label className="form-label" style={{ fontSize: '0.74rem' }}>GST Amount</label>
                    <input
                      type="number"
                      step="0.01"
                      className="form-input"
                      value={row.gstAmount}
                      onChange={(e) => handlePaymentFieldChange(idx, 'gstAmount', e.target.value)}
                    />
                  </div>
                  <div>
                    <label className="form-label" style={{ fontSize: '0.74rem' }}>Remarks</label>
                    <input
                      type="text"
                      className="form-input"
                      value={row.remarks}
                      onChange={(e) => handlePaymentFieldChange(idx, 'remarks', e.target.value)}
                      placeholder="Optional line remark"
                    />
                  </div>
                  <div style={{ display: 'flex', gap: '0.35rem', alignItems: 'center' }}>
                    <label className="btn-secondary" style={{ fontSize: '0.75rem', padding: '6px 10px', cursor: 'pointer', display: 'inline-flex', alignItems: 'center', gap: '0.3rem' }}>
                      <LucideUpload size={13} />
                      {uploadingSlot === `paymentDocuments_${idx}` ? 'Uploading...' : `Doc (${formState.files.paymentDocuments?.[idx]?.length || 0})`}
                      <input type="file" hidden multiple onChange={(e) => handleFileUpload('paymentDocuments', e.target.files, idx)} />
                    </label>
                    {formState.payments.length > 1 && (
                      <button type="button" className="btn-secondary" style={{ color: '#dc2626', padding: '6px 8px' }} onClick={() => removePaymentRow(idx)}>
                        <LucideTrash2 size={14} />
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>

            {/* Claim-Level Document Uploads */}
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '0.75rem', marginBottom: '1rem' }}>
              {[
                { key: 'documents', label: 'Claim Documents' },
                { key: 'supporting', label: 'Supporting Documents' },
                { key: 'approval', label: 'Pre-Approval Documents' },
              ].map((slot) => (
                <div key={slot.key} style={{ border: '1px dashed var(--border)', borderRadius: '8px', padding: '0.75rem' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.35rem' }}>
                    <span style={{ fontSize: '0.8rem', fontWeight: 600 }}>{slot.label}</span>
                    <label className="btn-secondary" style={{ fontSize: '0.74rem', padding: '3px 8px', cursor: 'pointer' }}>
                      {uploadingSlot === slot.key ? 'Uploading...' : 'Upload'}
                      <input type="file" hidden multiple onChange={(e) => handleFileUpload(slot.key, e.target.files)} />
                    </label>
                  </div>
                  <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>
                    {(formState.files[slot.key] || []).length === 0
                      ? 'No files attached'
                      : `${formState.files[slot.key].length} file(s) attached`}
                  </div>
                </div>
              ))}
            </div>

            <div style={{ marginBottom: '1rem' }}>
              <label className="form-label">Description</label>
              <textarea
                className="form-input"
                rows={2}
                value={formState.description}
                onChange={(e) => setFormState((prev) => ({ ...prev, description: e.target.value }))}
                placeholder="Claim description / notes"
              />
            </div>

            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.6rem' }}>
              <button type="button" className="btn-secondary" onClick={() => setFormOpen(false)}>
                Cancel
              </button>
              <button type="button" className="btn-secondary" disabled={submitting} onClick={() => handleSaveClaim(true)}>
                {submitting ? 'Saving...' : 'Save as Draft'}
              </button>
              <button type="button" className="btn-primary" disabled={submitting} onClick={() => handleSaveClaim(false)} style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
                <LucideCheckCircle2 size={15} />
                {submitting ? 'Submitting...' : 'Submit Claim'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Detail Modal */}
      {detailClaim && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(15, 23, 42, 0.6)',
            zIndex: 1000,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            padding: '1rem',
          }}
        >
          <div className="card" style={{ width: '100%', maxWidth: '780px', maxHeight: '90vh', overflowY: 'auto', padding: '1.3rem' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem' }}>
              <div>
                <h2 style={{ margin: 0, fontSize: '1.1rem', fontWeight: 700 }}>
                  Claim {detailClaim.claimNumber || detailClaim.claimNo || detailClaim.id}
                </h2>
                <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
                  {detailClaim.category} / {detailClaim.subCategory} · {detailClaim.frequency} · {detailClaim.status}
                </div>
              </div>
              <div style={{ display: 'flex', gap: '0.45rem' }}>
                <button type="button" className="btn-secondary" onClick={() => handleCombinedPdf(detailClaim.id)} style={{ fontSize: '0.78rem', display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
                  <LucideFileText size={14} /> Combined PDF
                </button>
                <button type="button" className="btn-secondary" onClick={() => setDetailClaim(null)} style={{ padding: '5px' }}>
                  <LucideX size={16} />
                </button>
              </div>
            </div>

            {detailLoading ? (
              <div style={{ padding: '1.5rem', textAlign: 'center', color: 'var(--text-muted)' }}>Loading latest claim snapshot...</div>
            ) : (
              <>
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(170px, 1fr))', gap: '0.75rem', marginBottom: '1rem', fontSize: '0.84rem' }}>
                  <div><strong>Circle:</strong> {detailClaim.circleName || detailClaim.circleId || '—'}</div>
                  <div><strong>District:</strong> {detailClaim.districtName || detailClaim.districtId || '—'}</div>
                  <div><strong>Block:</strong> {detailClaim.blockName || detailClaim.blockId || '—'}</div>
                  <div><strong>Period:</strong> {detailClaim.claimPeriodFrom || '—'} to {detailClaim.claimPeriodTo || '—'}</div>
                  <div><strong>Total:</strong> {formatMoney(computeClaimTotal(detailClaim))}</div>
                  <div><strong>Waiting Step:</strong> {detailClaim.currentStep || '—'}</div>
                </div>

                {detailClaim.description && (
                  <p style={{ background: '#f8fafc', padding: '0.7rem', borderRadius: '8px', fontSize: '0.84rem' }}>
                    {detailClaim.description}
                  </p>
                )}

                <h4 style={{ marginBottom: '0.4rem', fontSize: '0.9rem' }}>Payments / Entries</h4>
                <table className="data-table" style={{ width: '100%', marginBottom: '1rem' }}>
                  <thead>
                    <tr>
                      <th>#</th>
                      <th style={{ textAlign: 'right' }}>Basic</th>
                      <th style={{ textAlign: 'right' }}>GST %</th>
                      <th style={{ textAlign: 'right' }}>GST Amt</th>
                      <th>UTR / Mode</th>
                      <th>Remarks</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(detailClaim.payments || []).map((p, idx) => (
                      <tr key={p.id || idx}>
                        <td>{idx + 1}</td>
                        <td style={{ textAlign: 'right' }}>{formatMoney(p.amount)}</td>
                        <td style={{ textAlign: 'right' }}>{p.gstPercent ?? 0}%</td>
                        <td style={{ textAlign: 'right' }}>{formatMoney(p.gstAmount)}</td>
                        <td>{p.utrNo ? `${p.mode || ''} ${p.utrNo}` : '—'}</td>
                        <td>{p.remarks || '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>

                {/* Documents links */}
                <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
                  {(detailClaim.files?.documents || []).map((doc, idx) => (
                    <button
                      key={`doc_${idx}`}
                      type="button"
                      className="btn-secondary"
                      style={{ fontSize: '0.78rem' }}
                      onClick={() => handleOpenDocument(detailClaim.id, 'CLAIM_DOCUMENT', idx)}
                    >
                      Claim Document #{idx + 1}
                    </button>
                  ))}
                  {(detailClaim.files?.paymentDocuments || []).flat().map((doc, idx) => (
                    <button
                      key={`pdoc_${idx}`}
                      type="button"
                      className="btn-secondary"
                      style={{ fontSize: '0.78rem' }}
                      onClick={() => handleOpenDocument(detailClaim.id, 'PAYMENT_DOCUMENT', idx)}
                    >
                      Payment Document #{idx + 1}
                    </button>
                  ))}
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
