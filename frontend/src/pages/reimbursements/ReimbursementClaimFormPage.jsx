import React, { useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  LucideAlertTriangle,
  LucideArrowLeft,
  LucideCheckCircle2,
  LucideDownload,
  LucideFileSpreadsheet,
  LucideFileText,
  LucideHistory,
  LucidePlus,
  LucideSave,
  LucideTrash2,
  LucideUpload,
  LucideX,
} from 'lucide-react';
import '../../styles/components.css';
import { reimbursementService } from '../../services/reimbursementService';
import { useToast } from '../../context/ToastContext';
import { AuthContext } from '../../context/AuthContext';
import { NetInfraSessionBar } from './NetInfraSessionBar';
import {
  GST_RATES,
  REIMBURSEMENT_CATEGORY_TABS,
  RING_OPTIONS,
  computePackageNumber,
  hasLocationLevel,
  isPreApprovalRequired,
  isQaChargesCategory,
  normalizeTextKey,
  resolveCategoryCode,
  resolveSubCategoryCode,
  round2,
  shouldShowClaimPeriod,
  shouldShowProductName,
  shouldShowRing,
  toCodeFallback,
} from './reimbursementRules';

const MAX_FILES = 10;
const MAX_FILE_BYTES = 10 * 1024 * 1024;
const QTY_REGEX = /^\d{1,9}(\.\d{1,3})?$/;
const MONEY_REGEX = /^\d{1,12}(\.\d{1,2})?$/;

const createBlankPayment = (id) => ({
  _id: id,
  docType: '',
  docNo: '',
  docDate: '',
  productName: '',
  vendorOem: '',
  poNumber: '',
  poDate: '',
  quantity: '',
  offeredEqptValue: '',
  amount: '',
  gstPercent: '',
  gstAmount: '',
  remarks: '',
  status: 'PENDING',
  pdfs: [],
  keptDocuments: [],
});

const formatFileSize = (bytes) => {
  const b = Number(bytes || 0);
  if (b >= 1024 * 1024) return `${(b / (1024 * 1024)).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(b / 1024))} KB`;
};

const maskedAccountNo = (last4) => (last4 ? `XXXXXX${last4}` : '—');

const accountTypeText = (b) => {
  if (!b) return '—';
  if (b.accountTypeLabel) return b.accountTypeLabel;
  if (b.accountType === 'SAVINGS') return 'Savings';
  if (b.accountType === 'CURRENT') return 'Current';
  return b.accountType || '—';
};

const localDraftKey = (userId, slug) => `hero_rmb_draft_${userId || 'anon'}_${slug || 'claim'}`;

export const ReimbursementClaimFormPage = ({ mode = 'category' }) => {
  const { categorySlug, claimId: routeClaimId } = useParams();
  const navigate = useNavigate();
  const { showToast } = useToast();
  const { user } = useContext(AuthContext) || {};

  const isEditRoute = mode === 'edit' || Boolean(routeClaimId);

  const lockedTab = useMemo(() => {
    if (isEditRoute) return null;
    return (
      REIMBURSEMENT_CATEGORY_TABS.find((t) => t.slug === categorySlug) ||
      REIMBURSEMENT_CATEGORY_TABS[0]
    );
  }, [categorySlug, isEditRoute]);

  const nextPaymentIdRef = useRef(1);
  const allocPayment = useCallback(() => {
    nextPaymentIdRef.current += 1;
    return createBlankPayment(nextPaymentIdRef.current);
  }, []);

  // Upstream metadata
  const [catalog, setCatalog] = useState({ items: [], qaProducts: [], beneficiaries: [] });
  const [docTypes, setDocTypes] = useState([]);
  const [stateSettings, setStateSettings] = useState([]);
  const [locationMaster, setLocationMaster] = useState({ circles: [], districts: {}, blocks: {}, locations: {} });
  const [metaLoading, setMetaLoading] = useState(true);

  // Edit / original claim state
  const [loadingClaim, setLoadingClaim] = useState(false);
  const [originalClaim, setOriginalClaim] = useState(null);
  const [editingDraft, setEditingDraft] = useState(false);
  const [rejectedNote, setRejectedNote] = useState('');

  // Form state
  const [category, setCategory] = useState(lockedTab?.label || '');
  const [subCategory, setSubCategory] = useState('');
  const [frequency, setFrequency] = useState('');
  const [circleKey, setCircleKey] = useState('');
  const [district, setDistrict] = useState('');
  const [blockKey, setBlockKey] = useState('');
  const [ring, setRing] = useState('');
  const [gpValue, setGpValue] = useState('');
  const [claimPeriodFrom, setClaimPeriodFrom] = useState('');
  const [claimPeriodTo, setClaimPeriodTo] = useState('');
  const [payments, setPayments] = useState(() => [createBlankPayment(1)]);
  const [beneficiaryId, setBeneficiaryId] = useState('');

  // Pre-Approval
  const [preApproved, setPreApproved] = useState(false);
  const [preApprovedDate, setPreApprovedDate] = useState('');
  const [noteNo, setNoteNo] = useState('');
  const [approvalBaseAmount, setApprovalBaseAmount] = useState('');
  const [approvalGstPercent, setApprovalGstPercent] = useState('');
  const [approvalFiles, setApprovalFiles] = useState([]); // Array<{ file?: File, kept?: object, name: string, size: number }>

  // Claim Documents
  // Array<{ name: string, file?: File, kept?: object, fileName: string, size: number }>
  const [documents, setDocuments] = useState([]);
  const [keptSupporting, setKeptSupporting] = useState([]);
  const [fileErrors, setFileErrors] = useState({});

  // Notices & submission state
  const [paidEarlier, setPaidEarlier] = useState([]);
  const [submittedAttempt, setSubmittedAttempt] = useState(false);
  const [checkingDraft, setCheckingDraft] = useState(false);
  const [saving, setSaving] = useState(false);
  const [uploadProgress, setUploadProgress] = useState('');
  const [draftSavedAt, setDraftSavedAt] = useState('');

  // Bulk modal state (when on locked category route)
  const [bulkOpen, setBulkOpen] = useState(false);
  const [bulkFile, setBulkFile] = useState(null);
  const [bulkDownloading, setBulkDownloading] = useState(false);
  const [bulkUploading, setBulkUploading] = useState(false);
  const [bulkResult, setBulkResult] = useState(null);

  const slotInputRef = useRef(null);
  const slotTargetRef = useRef(null);

  // Load catalog, doc-types, state-settings, location master
  const loadMetadata = useCallback(async () => {
    setMetaLoading(true);
    try {
      const [catRes, docRes, stateRes, locMasterRes, hierRes] = await Promise.allSettled([
        reimbursementService.getCatalog(),
        reimbursementService.listMasters('doc-types', { includeInactive: true }),
        reimbursementService.listMasters('state-settings', { includeInactive: false }),
        reimbursementService.getLocationMaster(),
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
      if (docRes.status === 'fulfilled') {
        const list = Array.isArray(docRes.value?.data) ? docRes.value.data : docRes.value?.data?.content || [];
        setDocTypes(list.filter((d) => d?.active !== false && d?.name).map((d) => d.name));
      }
      if (stateRes.status === 'fulfilled') {
        const list = Array.isArray(stateRes.value?.data) ? stateRes.value.data : stateRes.value?.data?.content || [];
        setStateSettings(list);
      }

      if (locMasterRes.status === 'fulfilled' && locMasterRes.value?.data?.circles?.length) {
        const ld = locMasterRes.value.data;
        setLocationMaster({
          circles: Array.isArray(ld.circles) ? ld.circles : [],
          districts: ld.districts || {},
          blocks: ld.blocks || {},
          locations: ld.locations || {},
        });
      } else if (hierRes.status === 'fulfilled') {
        const hd = hierRes.value?.data || {};
        const districtsByCircle = {};
        (hd.districts || []).forEach((d) => {
          if (!districtsByCircle[d.circleId]) districtsByCircle[d.circleId] = [];
          districtsByCircle[d.circleId].push(d.name);
        });
        const blocksByDistrict = {};
        (hd.blocks || []).forEach((b) => {
          if (!blocksByDistrict[b.districtId]) blocksByDistrict[b.districtId] = [];
          blocksByDistrict[b.districtId].push({ key: b.id, value: b.name, projectPhase: '' });
        });
        const locsByBlock = {};
        (hd.gps || []).forEach((g) => {
          if (!locsByBlock[g.blockId]) locsByBlock[g.blockId] = [];
          locsByBlock[g.blockId].push({ key: g.id, value: g.name, projectPhase: '' });
        });
        setLocationMaster({
          circles: (hd.circles || []).map((c) => ({ key: c.id, value: c.name })),
          districts: districtsByCircle,
          blocks: blocksByDistrict,
          locations: locsByBlock,
        });
      }
    } finally {
      setMetaLoading(false);
    }
  }, []);

  useEffect(() => {
    loadMetadata();
  }, [loadMetadata]);

  // Reset form when switching sidebar category route
  useEffect(() => {
    if (isEditRoute || !lockedTab) return;
    setOriginalClaim(null);
    setEditingDraft(false);
    setRejectedNote('');
    setCategory(lockedTab.label);
    setSubCategory('');
    setFrequency('');
    setCircleKey('');
    setDistrict('');
    setBlockKey('');
    setRing('');
    setGpValue('');
    setClaimPeriodFrom('');
    setClaimPeriodTo('');
    setPayments([createBlankPayment(1)]);
    setBeneficiaryId('');
    setPreApproved(false);
    setPreApprovedDate('');
    setNoteNo('');
    setApprovalBaseAmount('');
    setApprovalGstPercent('');
    setApprovalFiles([]);
    setDocuments([]);
    setKeptSupporting([]);
    setFileErrors({});
    setPaidEarlier([]);
    setSubmittedAttempt(false);
    setCheckingDraft(false);
    setBulkOpen(false);
    setBulkFile(null);
    setBulkResult(null);

    // Check browser local draft
    try {
      const raw = localStorage.getItem(localDraftKey(user?.id, lockedTab.slug));
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && parsed.category === lockedTab.label) {
          setSubCategory(parsed.subCategory || '');
          setFrequency(parsed.frequency || '');
          setCircleKey(parsed.circleKey || '');
          setDistrict(parsed.district || '');
          setBlockKey(parsed.blockKey || '');
          setRing(parsed.ring || '');
          setGpValue(parsed.gpValue || '');
          setClaimPeriodFrom(parsed.claimPeriodFrom || '');
          setClaimPeriodTo(parsed.claimPeriodTo || '');
          setBeneficiaryId(parsed.beneficiaryId || '');
          setPreApproved(Boolean(parsed.preApproved));
          setPreApprovedDate(parsed.preApprovedDate || '');
          setNoteNo(parsed.noteNo || '');
          setApprovalBaseAmount(parsed.approvalBaseAmount || '');
          setApprovalGstPercent(parsed.approvalGstPercent ?? '');
          if (Array.isArray(parsed.payments) && parsed.payments.length > 0) {
            setPayments(
              parsed.payments.map((p, idx) => ({
                ...createBlankPayment(idx + 10),
                ...p,
                pdfs: [],
                keptDocuments: [],
              })),
            );
          }
          setDraftSavedAt(parsed.savedAt || '');
        }
      } else {
        setDraftSavedAt('');
      }
    } catch {
      setDraftSavedAt('');
    }
  }, [isEditRoute, lockedTab, user?.id]);

  // Load claim if editing /billing/reimbursement/claim/:claimId
  useEffect(() => {
    if (!isEditRoute || !routeClaimId) return;
    let cancelled = false;
    setLoadingClaim(true);
    reimbursementService
      .getClaim(routeClaimId)
      .then((res) => {
        if (cancelled) return;
        const c = res?.data;
        if (!c) {
          showToast('Claim not found.', 'error');
          navigate('/billing/status');
          return;
        }
        if (c.paidThenRejected) {
          showToast(`Claim ${c.claimId || routeClaimId} cannot be edited after payment rejection.`, 'error');
          navigate('/billing/status');
          return;
        }
        if (c.editable === false) {
          showToast(
            c.invoiced
              ? `Claim ${c.claimId || routeClaimId} is already invoiced.`
              : `You cannot edit claim ${c.claimId || routeClaimId}.`,
            'error',
          );
          navigate('/billing/status');
          return;
        }
        setOriginalClaim(c);
        setEditingDraft(c.status === 'DRAFT');
        if (c.status === 'REJECTED') {
          const rejStep = (c.approvalSteps || []).find((s) => s.decision === 'REJECTED');
          const who = rejStep?.actedByName || 'an approver';
          setRejectedNote(
            `Rejected by ${who}${rejStep?.remark ? `: ${rejStep.remark}` : ''}. Saving sends it for approval again.`,
          );
        }
        setCategory(c.category || '');
        setSubCategory(c.subCategory || '');
        setFrequency(c.frequency || '');
        setCircleKey(c.circleId || c.circleName || '');
        setDistrict(c.districtId || c.districtName || '');
        setBlockKey(c.blockId || '');
        setRing(c.ring || '');
        setGpValue(c.gpCode ? `${c.gpCode}|${c.projectPhase || ''}` : '');
        setClaimPeriodFrom(c.claimPeriodFrom ? String(c.claimPeriodFrom).slice(0, 10) : '');
        setClaimPeriodTo(c.claimPeriodTo ? String(c.claimPeriodTo).slice(0, 10) : '');
        setBeneficiaryId(c.beneficiary?.beneficiaryId || c.beneficiaryId || '');
        setPreApproved(Boolean(c.preApproved));
        setPreApprovedDate(c.preApprovedDate ? String(c.preApprovedDate).slice(0, 10) : '');
        setNoteNo(c.approvalNoteNo || '');
        setApprovalBaseAmount(c.approvalBaseAmount != null ? String(c.approvalBaseAmount) : '');
        setApprovalGstPercent(c.approvalGstPercent != null ? String(c.approvalGstPercent) : '');

        const strVal = (v) => (v == null ? '' : String(v));
        const payRows = (c.payments || []).map((p, idx) => {
          const keptPdfs = (c.attachments || [])
            .filter((a) => a.kind === 'PAYMENT_PDF' && a.paymentIndex === idx && a.path)
            .map((a) => ({
              kept: {
                fileName: a.fileName || 'payment.pdf',
                path: a.path,
                contentType: 'application/pdf',
                uploadedAt: a.uploadedAt || new Date().toISOString(),
                sizeBytes: 0,
              },
              fileName: a.fileName || 'payment.pdf',
              size: 0,
            }));
          const keptDocs = (c.attachments || [])
            .filter((a) => a.kind === 'PAYMENT_DOCUMENT' && a.paymentIndex === idx && a.path)
            .map((a) => ({
              fileName: a.fileName || 'document.pdf',
              path: a.path,
              contentType: 'application/pdf',
              uploadedAt: a.uploadedAt || new Date().toISOString(),
              sizeBytes: 0,
            }));
          return {
            _id: idx + 1,
            docType: p.docType || '',
            docNo: p.docNo || '',
            docDate: p.docDate ? String(p.docDate).slice(0, 10) : '',
            productName: p.productName || '',
            vendorOem: p.vendorOem || '',
            poNumber: p.poNumber || '',
            poDate: p.poDate ? String(p.poDate).slice(0, 10) : '',
            quantity: strVal(p.quantity),
            offeredEqptValue: strVal(p.offeredEqptValue),
            amount: strVal(p.amount),
            gstPercent: p.gstPercent != null ? String(p.gstPercent) : '',
            gstAmount: p.gstPercent == null ? strVal(p.gstAmount) : '',
            remarks: p.remarks || '',
            status: p.status || 'PENDING',
            pdfs: keptPdfs,
            keptDocuments: keptDocs,
          };
        });
        nextPaymentIdRef.current = payRows.length + 2;
        setPayments(payRows.length > 0 ? payRows : [createBlankPayment(1)]);

        const claimDocs = (c.attachments || [])
          .filter((a) => a.kind === 'CLAIM_DOCUMENT' && a.path)
          .map((a) => ({
            name: a.documentName || '',
            fileName: a.fileName || 'document.pdf',
            size: 0,
            kept: {
              fileName: a.fileName || 'document.pdf',
              path: a.path,
              contentType: 'application/pdf',
              uploadedAt: a.uploadedAt || new Date().toISOString(),
              sizeBytes: 0,
              documentName: a.documentName || null,
            },
          }));
        setDocuments(claimDocs);

        const appFiles = (c.attachments || [])
          .filter((a) => a.kind === 'APPROVAL' && a.path)
          .map((a) => ({
            name: a.fileName || 'approval.pdf',
            size: 0,
            kept: {
              fileName: a.fileName || 'approval.pdf',
              path: a.path,
              contentType: 'application/pdf',
              uploadedAt: a.uploadedAt || new Date().toISOString(),
              sizeBytes: 0,
            },
          }));
        setApprovalFiles(appFiles);

        const supp = (c.attachments || [])
          .filter((a) => a.kind === 'SUPPORTING' && a.path)
          .map((a) => ({
            fileName: a.fileName || 'supporting.pdf',
            path: a.path,
            contentType: 'application/pdf',
            uploadedAt: a.uploadedAt || new Date().toISOString(),
            sizeBytes: 0,
          }));
        setKeptSupporting(supp);
      })
      .catch((err) => {
        if (!cancelled) {
          showToast(err?.message || 'Could not load claim.', 'error');
          navigate('/billing/status');
        }
      })
      .finally(() => {
        if (!cancelled) setLoadingClaim(false);
      });

    return () => {
      cancelled = true;
    };
  }, [isEditRoute, routeClaimId, navigate, showToast]);

  // Derived catalog entries
  const categoriesList = useMemo(() => {
    const seen = [];
    catalog.items.forEach((it) => {
      if (it?.category && resolveCategoryCode(it) !== 'FOOD' && !seen.includes(it.category)) {
        seen.push(it.category);
      }
    });
    if (seen.length === 0) {
      REIMBURSEMENT_CATEGORY_TABS.forEach((t) => seen.push(t.label));
    }
    return seen;
  }, [catalog.items]);

  const categoryEntries = useMemo(() => {
    if (!category) return [];
    const targetCode = lockedTab?.code || resolveCategoryCode({ category });
    return catalog.items.filter((it) => {
      if (targetCode && it.categoryCode) {
        return it.categoryCode === targetCode || normalizeTextKey(it.category) === normalizeTextKey(category);
      }
      return normalizeTextKey(it.category) === normalizeTextKey(category);
    });
  }, [catalog.items, category, lockedTab?.code]);

  const subCategoryOptions = useMemo(
    () => categoryEntries.filter((it) => String(it.subCategory || '').trim() !== ''),
    [categoryEntries],
  );

  const activeEntry = useMemo(() => {
    if (!categoryEntries.length) return null;
    if (subCategory) {
      const exact = categoryEntries.find((it) => it.subCategory === subCategory);
      if (exact) return exact;
    }
    if (subCategoryOptions.length === 0) {
      return categoryEntries[0] || null;
    }
    return categoryEntries.find((it) => !it.subCategory && subCategory === '') || null;
  }, [categoryEntries, subCategoryOptions.length, subCategory]);

  // Auto-select single sub-category and single frequency when locked/loading
  useEffect(() => {
    if (!categoryEntries.length || originalClaim) return;
    if (!subCategory && subCategoryOptions.length === 1) {
      setSubCategory(subCategoryOptions[0].subCategory);
    }
  }, [categoryEntries.length, subCategoryOptions, subCategory, originalClaim]);

  useEffect(() => {
    if (!activeEntry) return;
    const freqs = activeEntry.frequencies || [];
    if (freqs.length === 1 && !frequency) {
      setFrequency(freqs[0].value);
    } else if (freqs.length > 0 && frequency && !freqs.some((f) => f.value === frequency)) {
      setFrequency(freqs.length === 1 ? freqs[0].value : '');
    }
  }, [activeEntry, frequency]);

  const categoryRef = useMemo(
    () => ({
      category,
      subCategory: activeEntry?.subCategory ?? subCategory,
      categoryCode: activeEntry?.categoryCode || lockedTab?.code || resolveCategoryCode({ category }),
      subCategoryCode: activeEntry?.subCategoryCode || null,
    }),
    [category, subCategory, activeEntry, lockedTab?.code],
  );

  const showQaCharges = isQaChargesCategory(categoryRef);
  const showClaimPeriod = shouldShowClaimPeriod(categoryRef);
  const showProductName = shouldShowProductName(categoryRef);
  const showRing = shouldShowRing(categoryRef);
  const preApprovalMandatory = isPreApprovalRequired(categoryRef);
  const locationLevel = activeEntry?.level || 'GP';
  const showCircle = Boolean(activeEntry);
  const showDistrict = showCircle && hasLocationLevel(locationLevel, 'DISTRICT');
  const showBlock = showCircle && hasLocationLevel(locationLevel, 'BLOCK');
  const showGp = showCircle && hasLocationLevel(locationLevel, 'GP');

  // Lock Pre-Approved YES when mandatory (Restoration / Supervision ROW)
  useEffect(() => {
    if (preApprovalMandatory) {
      setPreApproved(true);
    }
  }, [preApprovalMandatory]);

  // Merge original claim's geo into places if missing
  const places = useMemo(() => {
    const base = locationMaster || { circles: [], districts: {}, blocks: {}, locations: {} };
    if (!originalClaim) return base;
    const cId = originalClaim.circleId;
    const dId = originalClaim.districtId || originalClaim.districtName;
    const bId = originalClaim.blockId;
    const gId = originalClaim.gpCode;
    const next = {
      circles: [...(base.circles || [])],
      districts: { ...(base.districts || {}) },
      blocks: { ...(base.blocks || {}) },
      locations: { ...(base.locations || {}) },
    };
    if (cId && !next.circles.some((c) => c.key === cId)) {
      next.circles.push({ key: cId, value: originalClaim.circleName || cId });
    }
    if (cId && dId) {
      const list = next.districts[cId] || [];
      if (!list.includes(dId)) next.districts[cId] = [...list, dId];
    }
    if (dId && bId) {
      const list = next.blocks[dId] || [];
      if (!list.some((b) => b.key === bId)) {
        next.blocks[dId] = [...list, { key: bId, value: originalClaim.blockName || bId, projectPhase: originalClaim.projectPhase || '' }];
      }
    }
    if (bId && gId) {
      const list = next.locations[bId] || [];
      const phase = originalClaim.projectPhase || '';
      if (!list.some((g) => g.key === gId && (g.projectPhase || '') === phase)) {
        next.locations[bId] = [...list, { key: gId, value: originalClaim.gpName || gId, projectPhase: phase }];
      }
    }
    return next;
  }, [locationMaster, originalClaim]);

  const circles = places.circles || [];
  const districts = useMemo(() => (circleKey ? places.districts?.[circleKey] || [] : []), [places, circleKey]);
  const blocks = useMemo(() => (district ? places.blocks?.[district] || [] : []), [places, district]);

  const gpOptions = useMemo(() => {
    const raw = blockKey ? places.locations?.[blockKey] || [] : [];
    const nameCount = new Map();
    raw.forEach((g) => {
      const n = g.value || g.key;
      nameCount.set(n, (nameCount.get(n) || 0) + 1);
    });
    return raw.map((g) => {
      const name = g.value || g.key;
      const phase = g.projectPhase || '';
      const label = (nameCount.get(name) || 0) > 1 && phase ? `${name} (${phase})` : name;
      return {
        value: `${g.key}|${phase}`,
        code: g.key,
        name,
        phase,
        label,
      };
    });
  }, [places, blockKey]);

  const selectedCircleName = useMemo(
    () => circles.find((c) => c.key === circleKey)?.value || circleKey || '',
    [circles, circleKey],
  );

  const packageNumber = useMemo(
    () => computePackageNumber(selectedCircleName, stateSettings),
    [selectedCircleName, stateSettings],
  );

  const qaProductOptions = useMemo(() => {
    const base = catalog.qaProducts || [];
    const seen = new Set(base.map((p) => p.trim().toLowerCase()));
    const extra = [];
    (originalClaim?.payments || []).forEach((p) => {
      const pn = (p.productName || '').trim();
      if (pn && !seen.has(pn.toLowerCase())) {
        seen.add(pn.toLowerCase());
        extra.push(pn);
      }
    });
    return [...base, ...extra];
  }, [catalog.qaProducts, originalClaim]);

  const beneficiaryOptions = useMemo(() => {
    if (!category || !circleKey) return [];
    const subMatch = activeEntry?.subCategory ?? subCategory;
    const list = (catalog.beneficiaries || []).filter(
      (b) =>
        normalizeTextKey(b.category) === normalizeTextKey(category) &&
        normalizeTextKey(b.subCategory) === normalizeTextKey(subMatch) &&
        b.circleId === circleKey,
    );
    const origBen = originalClaim?.beneficiary;
    if (
      origBen &&
      origBen.beneficiaryId === beneficiaryId &&
      !list.some((b) => b.id === origBen.beneficiaryId) &&
      originalClaim?.circleId === circleKey
    ) {
      list.push({
        id: origBen.beneficiaryId,
        beneficiaryName: origBen.beneficiaryName,
        accountNoLast4: origBen.accountNoLast4,
        ifsc: origBen.ifsc,
        bankName: origBen.bankName,
        accountType: origBen.accountType,
        accountTypeLabel: origBen.accountTypeLabel,
      });
    }
    return list;
  }, [catalog.beneficiaries, category, subCategory, activeEntry?.subCategory, circleKey, originalClaim, beneficiaryId]);

  const selectedBeneficiary = useMemo(
    () => beneficiaryOptions.find((b) => b.id === beneficiaryId) || null,
    [beneficiaryOptions, beneficiaryId],
  );

  // Drop unmatched beneficiary when category/subcategory/circle changes
  useEffect(() => {
    if (beneficiaryId && !selectedBeneficiary && catalog.beneficiaries.length > 0) {
      setBeneficiaryId('');
    }
  }, [beneficiaryId, selectedBeneficiary, catalog.beneficiaries.length]);

  // Pre-Approval Amount with GST
  const approvalTotalAmount = useMemo(() => {
    if (approvalBaseAmount === '') return '';
    const base = Number(approvalBaseAmount) || 0;
    const gst = round2((base * (Number(approvalGstPercent) || 0)) / 100);
    return round2(base + gst).toFixed(2);
  }, [approvalBaseAmount, approvalGstPercent]);

  // Document boxes driven by activeEntry.initiatorDocuments / requiredDocuments
  const namedDocuments = useMemo(() => {
    const req = activeEntry?.initiatorDocuments || activeEntry?.requiredDocuments || [];
    return req.map((name) => ({ name, required: true }));
  }, [activeEntry]);

  const documentBoxes = useMemo(() => {
    const used = new Set();
    const boxes = namedDocuments.map(({ name, required }) => {
      const idx = documents.findIndex(
        (d, i) => !used.has(i) && String(d.name || '').trim().toLowerCase() === name.trim().toLowerCase(),
      );
      if (idx >= 0) {
        used.add(idx);
        return { name, item: documents[idx], itemIndex: idx, required };
      }
      return { name, item: null, itemIndex: -1, required };
    });

    documents.forEach((d, idx) => {
      if (!used.has(idx)) {
        boxes.push({ name: d.name || '', item: d, itemIndex: idx, required: false });
      }
    });

    if (documents.length < MAX_FILES) {
      boxes.push({ name: '', item: null, itemIndex: -1, required: false });
    }
    if (namedDocuments.length === 0 && boxes.length > 0) {
      boxes[0].required = true;
    }
    return boxes;
  }, [namedDocuments, documents]);

  // Paid earlier debounced check
  useEffect(() => {
    if (!activeEntry || !circleKey || !showClaimPeriod || !claimPeriodFrom || !claimPeriodTo || claimPeriodFrom > claimPeriodTo) {
      setPaidEarlier([]);
      return;
    }
    if (showDistrict && !district) {
      setPaidEarlier([]);
      return;
    }
    if (showBlock && !blockKey) {
      setPaidEarlier([]);
      return;
    }
    const selectedGp = showGp ? gpOptions.find((g) => g.value === gpValue) : null;
    if (showGp && !selectedGp) {
      setPaidEarlier([]);
      return;
    }

    const timer = setTimeout(() => {
      reimbursementService
        .getPaidEarlier({
          category: activeEntry.category,
          categoryCode: activeEntry.categoryCode || '',
          subCategory: activeEntry.subCategory || '',
          subCategoryCode: activeEntry.subCategoryCode || '',
          circleId: circleKey,
          districtId: showDistrict ? district : '',
          blockId: showBlock ? blockKey : '',
          gpId: selectedGp?.code || '',
          claimPeriodFrom,
          claimPeriodTo,
          excludeId: routeClaimId || '',
        })
        .then((res) => {
          const list = Array.isArray(res?.data) ? res.data : res?.data?.content || [];
          setPaidEarlier(list);
        })
        .catch(() => setPaidEarlier([]));
    }, 500);

    return () => clearTimeout(timer);
  }, [
    activeEntry,
    circleKey,
    district,
    blockKey,
    gpValue,
    gpOptions,
    claimPeriodFrom,
    claimPeriodTo,
    showClaimPeriod,
    showDistrict,
    showBlock,
    showGp,
    routeClaimId,
  ]);

  // Validation matching NetInfra (all errors vs draftErrors)
  const validationErrors = useMemo(() => {
    const errs = {};
    if (!category) errs.category = 'Select a category.';
    if (category && !activeEntry) errs.subCategory = 'Select a sub-category.';
    if (activeEntry && !frequency) errs.frequency = 'Select a billing frequency.';
    if (showCircle && !circleKey) errs.circle = 'Select a circle.';
    if (showDistrict && !district) errs.district = 'Select a district.';
    if (showBlock && !blockKey) errs.block = 'Select a block.';
    if (showGp && !gpValue) errs.gp = 'Select a GP.';

    if (showClaimPeriod) {
      if (!claimPeriodFrom) errs.claimPeriodFrom = 'Select the claim period from date.';
      if (!claimPeriodTo) {
        errs.claimPeriodTo = 'Select the claim period to date.';
      } else if (claimPeriodFrom && claimPeriodFrom > claimPeriodTo) {
        errs.claimPeriodTo = 'The to date cannot be before the from date.';
      }
    }

    const todayIso = new Date().toISOString().slice(0, 10);
    payments.forEach((p, idx) => {
      const prefix = `Payment ${idx + 1}:`;
      if (!p.docType) errs[`docTypeRequired${idx}`] = `${prefix} select the doc type.`;
      if (!String(p.docNo || '').trim()) errs[`docNoRequired${idx}`] = `${prefix} enter the doc no.`;
      if (!p.docDate) errs[`docDateRequired${idx}`] = `${prefix} select the doc date.`;

      if (showQaCharges) {
        if (!String(p.productName || '').trim()) errs[`productNameRequired${idx}`] = `${prefix} select the product name.`;
        if (!String(p.vendorOem || '').trim()) errs[`vendorOemRequired${idx}`] = `${prefix} enter the Vendor/OEM.`;
        if (!String(p.poNumber || '').trim()) errs[`poNumberRequired${idx}`] = `${prefix} enter the PO Number.`;
        if (!p.poDate) {
          errs[`poDateRequired${idx}`] = `${prefix} select the PO Date.`;
        } else if (p.poDate > todayIso) {
          errs[`poDate${idx}`] = `${prefix} the PO Date cannot be in the future.`;
        }
        if (p.quantity === '') {
          errs[`quantityRequired${idx}`] = `${prefix} enter the Qty.`;
        } else if (!QTY_REGEX.test(String(p.quantity)) || !(Number(p.quantity) > 0)) {
          errs[`quantity${idx}`] = `${prefix} enter a Qty more than 0 (max 3 decimals).`;
        }
        if (p.offeredEqptValue === '') {
          errs[`offeredEqptValueRequired${idx}`] = `${prefix} enter the Value of Offered Eqpt.`;
        } else if (!MONEY_REGEX.test(String(p.offeredEqptValue)) || !(Number(p.offeredEqptValue) > 0)) {
          errs[`offeredEqptValue${idx}`] = `${prefix} enter a Value of Offered Eqpt more than 0.`;
        }
      }

      if (p.amount === '') {
        errs[`amountRequired${idx}`] = `${prefix} enter ${showQaCharges ? 'the QA testing charges' : 'the basic amount'}.`;
      } else if (!(Number(p.amount) > 0)) {
        errs[`amount${idx}`] = `${prefix} enter an amount above zero.`;
      }

      if (p.gstPercent === '' || p.gstPercent == null) {
        errs[`gstPercentRequired${idx}`] = `${prefix} select the GST %.`;
      }
    });

    if (!selectedBeneficiary) errs.beneficiary = 'Select the beneficiary in Bank Details.';

    if (preApproved) {
      if (!String(noteNo || '').trim()) errs.noteNo = 'Enter the pre-approved note number.';
      if (approvalFiles.length === 0) errs.approvalFile = 'Attach the pre-approval PDF.';
    }
    if (preApprovalMandatory) {
      if (!preApprovedDate) errs.preApprovedDate = 'Select the pre-approved date.';
      if (!(Number(approvalBaseAmount) > 0)) errs.approvalBaseAmount = 'Enter the pre-approved amount above zero.';
    }

    const missingNamed = documentBoxes.filter((b) => b.required && !b.item && b.name).map((b) => b.name);
    if (missingNamed.length > 0) {
      errs.documents = `Attach the mandatory document(s): ${missingNamed.join(', ')}.`;
    } else if (documents.length === 0) {
      errs.documents = 'Attach at least 1 document (PDF) in Attach Document.';
    }

    return errs;
  }, [
    category,
    activeEntry,
    frequency,
    showCircle,
    circleKey,
    showDistrict,
    district,
    showBlock,
    blockKey,
    showGp,
    gpValue,
    showClaimPeriod,
    claimPeriodFrom,
    claimPeriodTo,
    payments,
    showQaCharges,
    selectedBeneficiary,
    preApproved,
    preApprovalMandatory,
    noteNo,
    approvalFiles.length,
    preApprovedDate,
    approvalBaseAmount,
    documentBoxes,
    documents.length,
  ]);

  const draftErrors = useMemo(() => {
    const out = {};
    const skipPattern = /^(docType|docNo|docDate|productName|vendorOem|poNumber|poDate|quantity|offeredEqptValue|amount|gstPercent)Required\d+$/;
    Object.entries(validationErrors).forEach(([k, v]) => {
      if (
        k === 'documents' ||
        k === 'approvalFile' ||
        k === 'preApprovedDate' ||
        k === 'approvalBaseAmount' ||
        k === 'beneficiary' ||
        skipPattern.test(k)
      ) {
        return;
      }
      out[k] = v;
    });
    return out;
  }, [validationErrors]);

  const getFieldError = (key) => {
    if (!submittedAttempt) return '';
    const map = checkingDraft ? draftErrors : validationErrors;
    return map[key] || map[key.replace(/(\d+)$/, 'Required$1')] || '';
  };

  // Handlers
  const handleCategoryChange = (val) => {
    setCategory(val);
    setSubCategory('');
    setFrequency('');
    setDistrict('');
    setBlockKey('');
    setGpValue('');
    setRing('');
    setClaimPeriodFrom('');
    setClaimPeriodTo('');
    setBeneficiaryId('');
    setPayments((prev) =>
      prev.map((p) => ({
        ...p,
        offeredEqptValue: '',
        vendorOem: '',
        poNumber: '',
        poDate: '',
        quantity: '',
      })),
    );
  };

  const handleSubCategoryChange = (val) => {
    setSubCategory(val);
    const matching = categoryEntries.find((it) => it.subCategory === val);
    const freqs = matching?.frequencies || [];
    setFrequency(freqs.length === 1 ? freqs[0].value : '');
    const nextRef = {
      category,
      subCategory: val,
      categoryCode: matching?.categoryCode || resolveCategoryCode({ category }),
      subCategoryCode: matching?.subCategoryCode || null,
    };
    if (!shouldShowRing(nextRef)) setRing('');
    const nextLevel = matching?.level || 'GP';
    if (!hasLocationLevel(nextLevel, 'DISTRICT')) {
      setDistrict('');
      setBlockKey('');
      setGpValue('');
    } else if (!hasLocationLevel(nextLevel, 'BLOCK')) {
      setBlockKey('');
      setGpValue('');
    } else if (!hasLocationLevel(nextLevel, 'GP')) {
      setGpValue('');
    }
    setBeneficiaryId('');
  };

  const updatePayment = (rowId, patch) => {
    setPayments((prev) =>
      prev.map((row) => {
        if (row._id !== rowId) return row;
        const next = { ...row, ...patch };
        const amt = Math.max(Number(next.amount) || 0, 0);
        if (next.gstPercent !== '' && next.gstPercent != null) {
          next.gstAmount = round2((amt * (Number(next.gstPercent) || 0)) / 100).toFixed(2);
        } else if (patch.gstPercent === '') {
          next.gstAmount = '';
        }
        return next;
      }),
    );
  };

  const validatePdfFile = (file) => {
    const isPdf = file.type === 'application/pdf' || String(file.name || '').toLowerCase().endsWith('.pdf');
    if (!isPdf) return `${file.name}: only PDF files are allowed.`;
    if (file.size > MAX_FILE_BYTES) return `${file.name}: must be at most 10 MB.`;
    return null;
  };

  const handlePickSlotFile = (e) => {
    const target = slotTargetRef.current;
    const files = Array.from(e.target.files || []);
    e.target.value = '';
    if (!target || files.length === 0) return;

    const existingCount = target.item ? documents.length - 1 : documents.length;
    const valid = [];
    const probs = [];
    files.forEach((f) => {
      const p = validatePdfFile(f);
      if (p) probs.push(p);
      else if (existingCount + valid.length >= MAX_FILES) {
        probs.push(`${f.name}: at most ${MAX_FILES} PDFs are allowed.`);
      } else {
        valid.push(f);
      }
    });
    setFileErrors((prev) => ({ ...prev, documents: probs.join(' ') || '' }));
    if (valid.length === 0) return;

    if (target.itemIndex >= 0) {
      setDocuments((prev) =>
        prev.map((d, idx) =>
          idx === target.itemIndex
            ? { name: target.name || d.name || '', file: valid[0], fileName: valid[0].name, size: valid[0].size }
            : d,
        ),
      );
    } else {
      setDocuments((prev) => [
        ...prev,
        ...valid.map((f, idx) => ({
          name: idx === 0 && target.name ? target.name : '',
          file: f,
          fileName: f.name,
          size: f.size,
        })),
      ]);
    }
  };

  const handlePickApprovalFile = (e) => {
    const files = Array.from(e.target.files || []);
    e.target.value = '';
    if (files.length === 0) return;
    const f = files[0];
    const p = validatePdfFile(f);
    if (p) {
      setFileErrors((prev) => ({ ...prev, approvalFile: p }));
      return;
    }
    setFileErrors((prev) => ({ ...prev, approvalFile: '' }));
    setApprovalFiles([{ file: f, name: f.name, size: f.size }]);
  };

  const resolveAreaBlock = async (cKey, dName) => {
    const districtList = dName ? [dName] : places.districts?.[cKey] || [];
    const candidateBlocks = districtList.flatMap((d) => (places.blocks?.[d] || []).map((b) => b.key));
    for (const blk of candidateBlocks.slice(0, 10)) {
      try {
        const res = await reimbursementService.getLocationSnapshotByBlock(blk);
        const snap = res?.data;
        if (
          snap &&
          normalizeTextKey(snap.circle) === normalizeTextKey(cKey) &&
          (!dName || normalizeTextKey(snap.district) === normalizeTextKey(dName))
        ) {
          return blk;
        }
      } catch {
        // try next block
      }
    }
    return candidateBlocks[0] || null;
  };

  const saveBrowserDraft = (reasonMessage) => {
    try {
      const savedAt = new Date().toISOString();
      const payload = {
        savedAt,
        category,
        subCategory,
        frequency,
        circleKey,
        district,
        blockKey,
        ring,
        gpValue,
        claimPeriodFrom,
        claimPeriodTo,
        beneficiaryId,
        preApproved,
        preApprovedDate,
        noteNo,
        approvalBaseAmount,
        approvalGstPercent,
        payments: payments.map(({ _id, pdfs, keptDocuments, ...rest }) => rest),
      };
      if (lockedTab?.slug) {
        localStorage.setItem(localDraftKey(user?.id, lockedTab.slug), JSON.stringify(payload));
      }
      setDraftSavedAt(savedAt);
      showToast(`${reasonMessage} Your form values have been kept as a browser draft.`, 'error');
    } catch {
      showToast(reasonMessage, 'error');
    }
  };

  const discardBrowserDraft = () => {
    if (lockedTab?.slug) {
      localStorage.removeItem(localDraftKey(user?.id, lockedTab.slug));
    }
    setDraftSavedAt('');
    setSubCategory(subCategoryOptions.length === 1 ? subCategoryOptions[0].subCategory : '');
    setFrequency('');
    setCircleKey('');
    setDistrict('');
    setBlockKey('');
    setRing('');
    setGpValue('');
    setClaimPeriodFrom('');
    setClaimPeriodTo('');
    setPayments([allocPayment()]);
    setBeneficiaryId('');
    setPreApproved(preApprovalMandatory);
    setPreApprovedDate('');
    setNoteNo('');
    setApprovalBaseAmount('');
    setApprovalGstPercent('');
    setApprovalFiles([]);
    setDocuments([]);
    setSubmittedAttempt(false);
    showToast('Saved browser draft discarded.', 'info');
  };

  const handleSubmit = async (isDraft = false) => {
    if (saving) return;
    setCheckingDraft(isDraft);
    setSubmittedAttempt(true);

    const activeErrs = Object.values(isDraft ? draftErrors : validationErrors);
    const circleObj = circles.find((c) => c.key === circleKey);
    const distVal = showDistrict ? district || null : null;
    const blockObj = showBlock ? blocks.find((b) => b.key === blockKey) : null;
    const gpObj = showGp ? gpOptions.find((g) => g.value === gpValue) : null;

    if (
      activeErrs.length > 0 ||
      !activeEntry ||
      !frequency ||
      !circleObj ||
      (showBlock && !blockObj) ||
      (showGp && !gpObj)
    ) {
      const first = activeErrs[0] || 'Please complete the required fields.';
      showToast(
        activeErrs.length > 1 ? `${first} (+${activeErrs.length - 1} more)` : first,
        'error',
      );
      return;
    }

    setSaving(true);
    try {
      let resolvedBlockId = blockObj?.key || null;
      if (!showBlock && !(originalClaim && originalClaim.locationLevel === locationLevel && originalClaim.circleId === circleKey)) {
        resolvedBlockId = await resolveAreaBlock(circleObj.key, distVal);
      }

      // Upload attached files
      const filledDocs = documentBoxes.filter((b) => Boolean(b.item));
      const newFilesTotal =
        filledDocs.filter((b) => b.item.file).length +
        (preApproved ? approvalFiles.filter((a) => a.file).length : 0);

      let uploadedIdx = 0;
      const uploadOne = async (entry, extra = {}) => {
        if (entry.kept) {
          return { ...entry.kept, ...extra };
        }
        uploadedIdx += 1;
        if (newFilesTotal > 0) setUploadProgress(`${uploadedIdx}/${newFilesTotal}`);
        const res = await reimbursementService.uploadClaimFile(entry.file);
        return {
          fileName: res.fileName,
          path: res.path,
          uploadedAt: res.uploadedAt,
          contentType: res.contentType,
          sizeBytes: res.sizeBytes,
          ...extra,
        };
      };

      const uploadedDocs = [];
      for (const box of filledDocs) {
        uploadedDocs.push(await uploadOne(box.item, { documentName: box.name || null }));
      }

      const uploadedApproval = [];
      if (preApproved) {
        for (const af of approvalFiles) {
          uploadedApproval.push(await uploadOne(af));
        }
      }

      const paymentPdfs = payments.map(() => []);
      const paymentDocs = payments.map((p) => p.keptDocuments || []);

      setUploadProgress('');

      const effectiveSub = activeEntry.subCategory ?? subCategory;
      const filesPayload = {
        documents: uploadedDocs,
        paymentPdfs,
        approval: uploadedApproval,
        supporting: keptSupporting,
      };
      if (paymentDocs.some((arr) => arr.length > 0)) {
        filesPayload.paymentDocuments = paymentDocs;
      }

      const payload = {
        category: activeEntry.category,
        subCategory: effectiveSub,
        categoryCode: activeEntry.categoryCode || resolveCategoryCode(categoryRef) || toCodeFallback(activeEntry.category),
        subCategoryCode: activeEntry.subCategoryCode || resolveSubCategoryCode(categoryRef) || null,
        frequency,
        circleId: circleObj.key,
        circleName: circleObj.value,
        districtId: distVal,
        districtName: distVal,
        blockId: resolvedBlockId,
        blockName: blockObj?.value || null,
        gpId: gpObj?.code || null,
        gpName: gpObj?.name || null,
        gpPhase: gpObj?.phase || null,
        claimPeriodFrom: showClaimPeriod && claimPeriodFrom ? claimPeriodFrom : null,
        claimPeriodTo: showClaimPeriod && claimPeriodTo ? claimPeriodTo : null,
        ring: showRing && ring ? ring : null,
        payments: payments.map((p) => {
          const baseAmt = p.amount === '' ? null : Number(p.amount);
          const gstPct = p.gstPercent === '' || p.gstPercent == null ? null : Number(p.gstPercent);
          const gstAmt =
            baseAmt != null && gstPct != null
              ? round2((baseAmt * gstPct) / 100)
              : p.gstAmount !== ''
                ? Number(p.gstAmount)
                : null;
          return {
            docType: p.docType || null,
            docNo: String(p.docNo || '').trim() || null,
            docDate: p.docDate || null,
            productName: showProductName
              ? showQaCharges
                ? String(p.productName || '').trim() || null
                : String(effectiveSub || '').trim() || null
              : null,
            vendorOem: showQaCharges ? String(p.vendorOem || '').trim() || null : null,
            poNumber: showQaCharges ? String(p.poNumber || '').trim() || null : null,
            poDate: showQaCharges && p.poDate ? p.poDate : null,
            quantity: showQaCharges && p.quantity !== '' ? Number(p.quantity) : null,
            offeredEqptValue: showQaCharges && p.offeredEqptValue !== '' ? Number(p.offeredEqptValue) : null,
            amount: baseAmt,
            gstPercent: gstPct,
            gstAmount: gstAmt,
            remarks: String(p.remarks || '').trim() || null,
            status: null,
            paymentId: null,
            paidInvoiceNo: null,
            paidInvoiceAmount: null,
            mode: null,
            paymentDate: null,
          };
        }),
        preApproved: Boolean(preApproved),
        preApprovedBy: preApproved && originalClaim?.preApprovedBy ? originalClaim.preApprovedBy : null,
        preApprovedNo: preApproved && originalClaim?.preApprovedNo ? originalClaim.preApprovedNo : null,
        preApprovedDate: preApproved && preApprovedDate ? preApprovedDate : null,
        approvalNoteNo: preApproved ? String(noteNo || '').trim() : null,
        approvalDate: preApproved && originalClaim?.approvalDate ? originalClaim.approvalDate : null,
        approvalAmount: preApproved && approvalTotalAmount !== '' ? Number(approvalTotalAmount) : null,
        approvalGstPercent: preApproved && approvalGstPercent !== '' ? Number(approvalGstPercent) : null,
        approvalBaseAmount: preApproved && approvalBaseAmount !== '' ? Number(approvalBaseAmount) : null,
        description: originalClaim?.description || null,
        beneficiaryId: selectedBeneficiary?.id || null,
        files: filesPayload,
        draft: Boolean(isDraft),
      };

      const res = routeClaimId
        ? await reimbursementService.updateClaim(routeClaimId, payload)
        : await reimbursementService.createClaim(payload);

      if (lockedTab?.slug && !routeClaimId) {
        localStorage.removeItem(localDraftKey(user?.id, lockedTab.slug));
      }

      const savedClaimId = res?.data?.claimId || res?.data?.id || routeClaimId || '';
      if (isDraft) {
        showToast('Claim saved as draft on NetInfra.', 'success');
      } else if (rejectedNote) {
        showToast(`Claim ${savedClaimId} resubmitted for approval.`, 'success');
      } else if (editingDraft) {
        showToast(`Claim ${savedClaimId} sent for approval.`, 'success');
      } else if (routeClaimId) {
        showToast(`Claim ${savedClaimId} updated.`, 'success');
      } else {
        showToast(`Claim ${savedClaimId} sent for approval.`, 'success');
      }

      navigate('/billing/status');
    } catch (err) {
      const msg = err?.message || 'Could not submit the claim.';
      if (!routeClaimId && !isDraft) {
        saveBrowserDraft(msg);
      } else {
        showToast(msg, 'error');
      }
    } finally {
      setSaving(false);
      setUploadProgress('');
    }
  };

  // Bulk Upload Handlers for active category
  const handleBulkTemplateDownload = async () => {
    const targetCat = category || lockedTab?.label;
    if (!targetCat) return;
    setBulkDownloading(true);
    try {
      await reimbursementService.downloadBulkTemplate(targetCat);
      showToast(`Downloaded bulk template for ${targetCat}.`, 'success');
    } catch (err) {
      showToast(err?.message || 'Failed to download template.', 'error');
    } finally {
      setBulkDownloading(false);
    }
  };

  const handleBulkUploadSubmit = async (e) => {
    e.preventDefault();
    const targetCat = category || lockedTab?.label;
    if (!targetCat || !bulkFile) return;
    setBulkUploading(true);
    setBulkResult(null);
    try {
      const res = await reimbursementService.uploadBulkClaims(targetCat, bulkFile);
      setBulkResult(res?.data || res);
      showToast('Bulk upload completed.', 'success');
    } catch (err) {
      showToast(err?.message || 'Bulk upload failed.', 'error');
    } finally {
      setBulkUploading(false);
    }
  };

  const pageTitle = isEditRoute
    ? editingDraft
      ? `Edit Draft ${originalClaim?.claimId || ''}`
      : `Edit Claim ${originalClaim?.claimId || ''}`
    : lockedTab?.label || category || 'Reimbursement Claim';

  const qaWarningForRow = (p) => {
    if (!showQaCharges || p.offeredEqptValue === '' || p.amount === '') return '';
    const offered = Number(p.offeredEqptValue);
    const amt = Number(p.amount);
    if (!(offered > 0) || !(amt > 0)) return '';
    const expectedPaise = Math.round(offered);
    if (Math.round(amt * 100) === expectedPaise) return '';
    return `QA Testing Charges should be 1% of Value of Offered Eqpt (₹${(expectedPaise / 100).toLocaleString('en-IN', {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })}).`;
  };

  return (
    <div className="page-container">
      {/* Header */}
      <div
        className="page-header"
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'flex-start',
          flexWrap: 'wrap',
          gap: '1rem',
          marginBottom: '1rem',
        }}
      >
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', flexWrap: 'wrap' }}>
            <h1 className="page-title" style={{ margin: 0 }}>{pageTitle}</h1>
            {activeEntry?.level && (
              <span
                style={{
                  fontSize: '0.72rem',
                  fontWeight: 700,
                  padding: '0.2rem 0.55rem',
                  borderRadius: '999px',
                  background: '#eff6ff',
                  color: '#1d4ed8',
                  border: '1px solid #bfdbfe',
                }}
              >
                {activeEntry.level} LEVEL
              </span>
            )}
            {activeEntry?.type && (
              <span
                style={{
                  fontSize: '0.72rem',
                  fontWeight: 600,
                  padding: '0.2rem 0.55rem',
                  borderRadius: '999px',
                  background: '#f8fafc',
                  color: '#475569',
                  border: '1px solid #cbd5e1',
                }}
              >
                {activeEntry.type}
              </span>
            )}
          </div>
          <p className="page-subtitle">
            {isEditRoute
              ? 'Update and resubmit claim details aligned with NetInfra reimbursement catalog rules'
              : `Submit ${pageTitle} reimbursement claim (fields, documents, and validations match NetInfra)`}
          </p>
        </div>

        <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
          <button
            type="button"
            className="btn-secondary"
            onClick={() => navigate('/billing/status')}
            style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}
          >
            <LucideArrowLeft size={15} /> Claim Status
          </button>
          {!isEditRoute && (
            <button
              type="button"
              className="btn-primary"
              onClick={() => setBulkOpen(true)}
              style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}
            >
              <LucideUpload size={15} /> Bulk Upload
            </button>
          )}
        </div>
      </div>

      <NetInfraSessionBar onSessionChange={loadMetadata} />

      {/* Notices */}
      {rejectedNote && (
        <div
          className="card"
          style={{
            padding: '0.8rem 1rem',
            marginBottom: '1rem',
            borderColor: '#fecaca',
            background: '#fef2f2',
            color: '#991b1b',
            display: 'flex',
            alignItems: 'center',
            gap: '0.55rem',
          }}
        >
          <LucideAlertTriangle size={18} />
          <span style={{ fontSize: '0.85rem' }}>{rejectedNote}</span>
        </div>
      )}

      {paidEarlier.length > 0 && (
        <div
          className="card"
          style={{
            padding: '0.8rem 1rem',
            marginBottom: '1rem',
            borderColor: '#fcd34d',
            background: '#fef3c7',
            color: '#92400e',
            display: 'flex',
            alignItems: 'flex-start',
            gap: '0.55rem',
          }}
        >
          <LucideHistory size={18} style={{ flexShrink: 0, marginTop: '2px' }} />
          <div style={{ fontSize: '0.84rem' }}>
            <strong>Paid Earlier Alert:</strong> An earlier claim for this period was paid and then rejected:{' '}
            {paidEarlier
              .map((c) => `${c.claimId || c.id}${c.utrNos?.length ? ` (UTR ${c.utrNos.join(', ')})` : ''}`)
              .join('; ')}
            . Check before paying again.
          </div>
        </div>
      )}

      {draftSavedAt && !isEditRoute && (
        <div
          className="card"
          style={{
            padding: '0.7rem 1rem',
            marginBottom: '1rem',
            background: '#eff6ff',
            borderColor: '#bfdbfe',
            color: '#1e3a8a',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: '0.75rem',
            flexWrap: 'wrap',
          }}
        >
          <span style={{ fontSize: '0.83rem' }}>
            <LucideSave size={14} style={{ verticalAlign: 'middle', marginRight: '6px' }} />
            <strong>Draft</strong> saved locally on {new Date(draftSavedAt).toLocaleString()} until submitted.
          </span>
          <button type="button" className="btn-secondary" style={{ fontSize: '0.78rem', padding: '4px 10px' }} onClick={discardBrowserDraft}>
            Discard draft
          </button>
        </div>
      )}

      {loadingClaim || metaLoading ? (
        <div className="card" style={{ padding: '2.5rem', textAlign: 'center', color: 'var(--text-muted)' }}>
          Loading NetInfra reimbursement form configuration...
        </div>
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            handleSubmit(false);
          }}
          style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}
        >
          {/* Section 1: Claim details */}
          <section className="card" style={{ padding: '1.2rem' }}>
            <h2 style={{ margin: '0 0 0.9rem 0', fontSize: '1.02rem', fontWeight: 700 }}>Claim details</h2>

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '0.85rem' }}>
              <div>
                <label className="form-label">Category <span style={{ color: '#dc2626' }}>*</span></label>
                <select
                  className="form-input"
                  value={category}
                  disabled={Boolean(lockedTab)}
                  onChange={(e) => handleCategoryChange(e.target.value)}
                >
                  <option value="">Select Category</option>
                  {categoriesList.map((c) => (
                    <option key={c} value={c}>{c}</option>
                  ))}
                </select>
                {getFieldError('category') && <p style={{ color: '#b91c1c', fontSize: '0.76rem', margin: '4px 0 0' }}>{getFieldError('category')}</p>}
              </div>

              <div>
                <label className="form-label">Sub-Category <span style={{ color: '#dc2626' }}>*</span></label>
                <select
                  className="form-input"
                  value={subCategory}
                  disabled={!category || subCategoryOptions.length === 0}
                  onChange={(e) => handleSubCategoryChange(e.target.value)}
                >
                  <option value="">
                    {category && subCategoryOptions.length === 0 ? '—' : 'Select Sub-Category'}
                  </option>
                  {subCategoryOptions.map((sc) => (
                    <option key={sc.subCategoryCode || sc.subCategory} value={sc.subCategory}>
                      {sc.subCategory}
                    </option>
                  ))}
                </select>
                {getFieldError('subCategory') && <p style={{ color: '#b91c1c', fontSize: '0.76rem', margin: '4px 0 0' }}>{getFieldError('subCategory')}</p>}
              </div>

              <div>
                <label className="form-label">Billing Frequency <span style={{ color: '#dc2626' }}>*</span></label>
                <select
                  className="form-input"
                  value={frequency}
                  disabled={!activeEntry}
                  onChange={(e) => setFrequency(e.target.value)}
                >
                  <option value="">Select Billing Frequency</option>
                  {(activeEntry?.frequencies || []).map((f) => (
                    <option key={f.value} value={f.value}>{f.label || f.value}</option>
                  ))}
                </select>
                {getFieldError('frequency') && <p style={{ color: '#b91c1c', fontSize: '0.76rem', margin: '4px 0 0' }}>{getFieldError('frequency')}</p>}
              </div>

              {showCircle && (
                <div>
                  <label className="form-label">Circle <span style={{ color: '#dc2626' }}>*</span></label>
                  <select
                    className="form-input"
                    value={circleKey}
                    onChange={(e) => {
                      setCircleKey(e.target.value);
                      setDistrict('');
                      setBlockKey('');
                      setGpValue('');
                      setBeneficiaryId('');
                    }}
                  >
                    <option value="">Select Circle</option>
                    {circles.map((c) => (
                      <option key={c.key} value={c.key}>{c.value}</option>
                    ))}
                  </select>
                  {getFieldError('circle') && <p style={{ color: '#b91c1c', fontSize: '0.76rem', margin: '4px 0 0' }}>{getFieldError('circle')}</p>}
                </div>
              )}

              {showDistrict && (
                <div>
                  <label className="form-label">District <span style={{ color: '#dc2626' }}>*</span></label>
                  <select
                    className="form-input"
                    value={district}
                    disabled={districts.length === 0}
                    onChange={(e) => {
                      setDistrict(e.target.value);
                      setBlockKey('');
                      setGpValue('');
                    }}
                  >
                    <option value="">{circleKey ? 'Select District' : 'Select a circle first'}</option>
                    {districts.map((d) => (
                      <option key={d} value={d}>{d}</option>
                    ))}
                  </select>
                  {getFieldError('district') && <p style={{ color: '#b91c1c', fontSize: '0.76rem', margin: '4px 0 0' }}>{getFieldError('district')}</p>}
                </div>
              )}

              {showBlock && (
                <div>
                  <label className="form-label">Block <span style={{ color: '#dc2626' }}>*</span></label>
                  <select
                    className="form-input"
                    value={blockKey}
                    disabled={blocks.length === 0}
                    onChange={(e) => {
                      setBlockKey(e.target.value);
                      setGpValue('');
                    }}
                  >
                    <option value="">{district ? 'Select Block' : 'Select a district first'}</option>
                    {blocks.map((b) => (
                      <option key={b.key} value={b.key}>{b.value}</option>
                    ))}
                  </select>
                  {getFieldError('block') && <p style={{ color: '#b91c1c', fontSize: '0.76rem', margin: '4px 0 0' }}>{getFieldError('block')}</p>}
                </div>
              )}

              {showRing && (
                <div>
                  <label className="form-label">Ring</label>
                  <select
                    className="form-input"
                    value={ring}
                    onChange={(e) => setRing(e.target.value)}
                  >
                    <option value="">Select Ring</option>
                    {RING_OPTIONS.map((r) => (
                      <option key={r} value={r}>{r}</option>
                    ))}
                  </select>
                </div>
              )}

              {showGp && (
                <div>
                  <label className="form-label">GP <span style={{ color: '#dc2626' }}>*</span></label>
                  <select
                    className="form-input"
                    value={gpValue}
                    disabled={gpOptions.length === 0}
                    onChange={(e) => setGpValue(e.target.value)}
                  >
                    <option value="">
                      {blockKey ? (gpOptions.length ? 'Select GP' : 'No GPs in this block') : 'Select a block first'}
                    </option>
                    {gpOptions.map((g) => (
                      <option key={g.value} value={g.value}>{g.label}</option>
                    ))}
                  </select>
                  {getFieldError('gp') && <p style={{ color: '#b91c1c', fontSize: '0.76rem', margin: '4px 0 0' }}>{getFieldError('gp')}</p>}
                </div>
              )}

              {showClaimPeriod && (
                <>
                  <div>
                    <label className="form-label">Claim Period (From) <span style={{ color: '#dc2626' }}>*</span></label>
                    <input
                      type="date"
                      className="form-input"
                      value={claimPeriodFrom}
                      max={claimPeriodTo || undefined}
                      onChange={(e) => setClaimPeriodFrom(e.target.value)}
                    />
                    {getFieldError('claimPeriodFrom') && <p style={{ color: '#b91c1c', fontSize: '0.76rem', margin: '4px 0 0' }}>{getFieldError('claimPeriodFrom')}</p>}
                  </div>
                  <div>
                    <label className="form-label">Claim Period (To) <span style={{ color: '#dc2626' }}>*</span></label>
                    <input
                      type="date"
                      className="form-input"
                      value={claimPeriodTo}
                      min={claimPeriodFrom || undefined}
                      onChange={(e) => setClaimPeriodTo(e.target.value)}
                    />
                    {getFieldError('claimPeriodTo') && <p style={{ color: '#b91c1c', fontSize: '0.76rem', margin: '4px 0 0' }}>{getFieldError('claimPeriodTo')}</p>}
                  </div>
                </>
              )}
            </div>
          </section>

          {/* Section 2: Reimbursement Details */}
          <section className="card" style={{ padding: '1.2rem' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.9rem' }}>
              <h2 style={{ margin: 0, fontSize: '1.02rem', fontWeight: 700 }}>Reimbursement Details</h2>
              <button
                type="button"
                className="btn-secondary"
                style={{ fontSize: '0.8rem', padding: '5px 12px', display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}
                onClick={() => setPayments((prev) => [...prev, allocPayment()])}
              >
                <LucidePlus size={14} /> Add Entry
              </button>
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
              {payments.map((row, idx) => {
                const basicVal = Math.max(Number(row.amount) || 0, 0);
                const gstVal =
                  row.gstPercent !== '' && row.gstPercent != null
                    ? round2((basicVal * (Number(row.gstPercent) || 0)) / 100)
                    : round2(Math.max(Number(row.gstAmount) || 0, 0));
                const totalVal = round2(basicVal + gstVal);
                const qaWarn = qaWarningForRow(row);

                return (
                  <div
                    key={row._id}
                    style={{
                      border: '1px solid var(--border)',
                      borderRadius: '10px',
                      padding: '1rem',
                      background: '#fcfcfd',
                    }}
                  >
                    {payments.length > 1 && (
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.75rem' }}>
                        <h3 style={{ margin: 0, fontSize: '0.92rem', fontWeight: 700 }}>Reimbursement Details {idx + 1}</h3>
                        <button
                          type="button"
                          className="btn-secondary"
                          style={{ color: '#dc2626', fontSize: '0.78rem', padding: '4px 10px', display: 'inline-flex', alignItems: 'center', gap: '0.3rem' }}
                          onClick={() => setPayments((prev) => prev.filter((r) => r._id !== row._id))}
                        >
                          <LucideTrash2 size={13} /> Remove
                        </button>
                      </div>
                    )}

                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: '0.8rem' }}>
                      <div>
                        <label className="form-label">Doc Type <span style={{ color: '#dc2626' }}>*</span></label>
                        <select
                          className="form-input"
                          value={row.docType}
                          onChange={(e) => updatePayment(row._id, { docType: e.target.value })}
                        >
                          <option value="">Search or select document type</option>
                          {docTypes.map((dt) => (
                            <option key={dt} value={dt}>{dt}</option>
                          ))}
                        </select>
                        {getFieldError(`docType${idx}`) && <p style={{ color: '#b91c1c', fontSize: '0.76rem', margin: '4px 0 0' }}>{getFieldError(`docType${idx}`)}</p>}
                      </div>

                      <div>
                        <label className="form-label">Doc No <span style={{ color: '#dc2626' }}>*</span></label>
                        <input
                          type="text"
                          className="form-input"
                          maxLength={80}
                          value={row.docNo}
                          onChange={(e) => updatePayment(row._id, { docNo: e.target.value })}
                          placeholder="Enter document number"
                        />
                        {getFieldError(`docNo${idx}`) && <p style={{ color: '#b91c1c', fontSize: '0.76rem', margin: '4px 0 0' }}>{getFieldError(`docNo${idx}`)}</p>}
                      </div>

                      <div>
                        <label className="form-label">Doc Date <span style={{ color: '#dc2626' }}>*</span></label>
                        <input
                          type="date"
                          className="form-input"
                          value={row.docDate}
                          onChange={(e) => updatePayment(row._id, { docDate: e.target.value })}
                        />
                        {getFieldError(`docDate${idx}`) && <p style={{ color: '#b91c1c', fontSize: '0.76rem', margin: '4px 0 0' }}>{getFieldError(`docDate${idx}`)}</p>}
                      </div>

                      <div>
                        <label className="form-label">Package Number</label>
                        <input type="text" className="form-input" readOnly value={packageNumber} placeholder="Auto" />
                      </div>

                      {showQaCharges ? (
                        <div>
                          <label className="form-label">Product Name <span style={{ color: '#dc2626' }}>*</span></label>
                          <select
                            className="form-input"
                            value={row.productName}
                            onChange={(e) => updatePayment(row._id, { productName: e.target.value })}
                          >
                            <option value="">Search or select product</option>
                            {qaProductOptions.map((pn) => (
                              <option key={pn} value={pn}>{pn}</option>
                            ))}
                          </select>
                          {getFieldError(`productName${idx}`) && <p style={{ color: '#b91c1c', fontSize: '0.76rem', margin: '4px 0 0' }}>{getFieldError(`productName${idx}`)}</p>}
                        </div>
                      ) : showProductName ? (
                        <div>
                          <label className="form-label">Product Name</label>
                          <input type="text" className="form-input" readOnly value={subCategory} placeholder="Auto (from sub category)" />
                        </div>
                      ) : null}

                      {showQaCharges && (
                        <>
                          <div>
                            <label className="form-label">Vendor/OEM <span style={{ color: '#dc2626' }}>*</span></label>
                            <input
                              type="text"
                              className="form-input"
                              maxLength={150}
                              value={row.vendorOem}
                              onChange={(e) => updatePayment(row._id, { vendorOem: e.target.value })}
                              placeholder="Enter vendor or OEM"
                            />
                            {getFieldError(`vendorOem${idx}`) && <p style={{ color: '#b91c1c', fontSize: '0.76rem', margin: '4px 0 0' }}>{getFieldError(`vendorOem${idx}`)}</p>}
                          </div>

                          <div>
                            <label className="form-label">PO Number <span style={{ color: '#dc2626' }}>*</span></label>
                            <input
                              type="text"
                              className="form-input"
                              maxLength={80}
                              value={row.poNumber}
                              onChange={(e) => updatePayment(row._id, { poNumber: e.target.value })}
                              placeholder="Enter PO number"
                            />
                            {getFieldError(`poNumber${idx}`) && <p style={{ color: '#b91c1c', fontSize: '0.76rem', margin: '4px 0 0' }}>{getFieldError(`poNumber${idx}`)}</p>}
                          </div>

                          <div>
                            <label className="form-label">PO Date <span style={{ color: '#dc2626' }}>*</span></label>
                            <input
                              type="date"
                              className="form-input"
                              max={new Date().toISOString().slice(0, 10)}
                              value={row.poDate}
                              onChange={(e) => updatePayment(row._id, { poDate: e.target.value })}
                            />
                            {getFieldError(`poDate${idx}`) && <p style={{ color: '#b91c1c', fontSize: '0.76rem', margin: '4px 0 0' }}>{getFieldError(`poDate${idx}`)}</p>}
                          </div>

                          <div>
                            <label className="form-label">Qty <span style={{ color: '#dc2626' }}>*</span></label>
                            <input
                              type="number"
                              min="0.001"
                              step="0.001"
                              className="form-input"
                              value={row.quantity}
                              onChange={(e) => updatePayment(row._id, { quantity: e.target.value })}
                              placeholder="Enter quantity"
                            />
                            {getFieldError(`quantity${idx}`) && <p style={{ color: '#b91c1c', fontSize: '0.76rem', margin: '4px 0 0' }}>{getFieldError(`quantity${idx}`)}</p>}
                          </div>

                          <div>
                            <label className="form-label">Value of Offered Eqpt (Rs) <span style={{ color: '#dc2626' }}>*</span></label>
                            <input
                              type="number"
                              min="0.01"
                              step="0.01"
                              className="form-input"
                              value={row.offeredEqptValue}
                              onChange={(e) => updatePayment(row._id, { offeredEqptValue: e.target.value })}
                              placeholder="Enter value of offered eqpt"
                            />
                            {getFieldError(`offeredEqptValue${idx}`) && <p style={{ color: '#b91c1c', fontSize: '0.76rem', margin: '4px 0 0' }}>{getFieldError(`offeredEqptValue${idx}`)}</p>}
                          </div>
                        </>
                      )}

                      <div>
                        <label className="form-label">
                          {showQaCharges ? 'QA Testing Charges' : 'Basic Amount'} <span style={{ color: '#dc2626' }}>*</span>
                        </label>
                        <input
                          type="number"
                          min="0.01"
                          step="0.01"
                          className="form-input"
                          value={row.amount}
                          onChange={(e) => updatePayment(row._id, { amount: e.target.value })}
                          placeholder="Enter amount"
                        />
                        {getFieldError(`amount${idx}`) ? (
                          <p style={{ color: '#b91c1c', fontSize: '0.76rem', margin: '4px 0 0' }}>{getFieldError(`amount${idx}`)}</p>
                        ) : qaWarn ? (
                          <p style={{ color: '#b45309', fontSize: '0.76rem', margin: '4px 0 0' }}>{qaWarn}</p>
                        ) : null}
                      </div>

                      <div>
                        <label className="form-label">GST % <span style={{ color: '#dc2626' }}>*</span></label>
                        <select
                          className="form-input"
                          value={row.gstPercent}
                          onChange={(e) => updatePayment(row._id, { gstPercent: e.target.value })}
                        >
                          <option value="">Select GST %</option>
                          {GST_RATES.map((rate) => (
                            <option key={rate} value={String(rate)}>{rate}%</option>
                          ))}
                        </select>
                        {getFieldError(`gstPercent${idx}`) && <p style={{ color: '#b91c1c', fontSize: '0.76rem', margin: '4px 0 0' }}>{getFieldError(`gstPercent${idx}`)}</p>}
                      </div>

                      <div>
                        <label className="form-label">GST Amount</label>
                        <input type="text" className="form-input" readOnly value={gstVal.toFixed(2)} />
                      </div>

                      <div>
                        <label className="form-label">Total Amount</label>
                        <input type="text" className="form-input" readOnly value={totalVal.toFixed(2)} style={{ fontWeight: 700 }} />
                      </div>

                      <div style={{ gridColumn: '1 / -1' }}>
                        <label className="form-label">Remarks</label>
                        <input
                          type="text"
                          className="form-input"
                          maxLength={500}
                          value={row.remarks}
                          onChange={(e) => updatePayment(row._id, { remarks: e.target.value })}
                          placeholder="Enter remarks"
                        />
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </section>

          {/* Section 3: Bank Details */}
          <section className="card" style={{ padding: '1.2rem' }}>
            <h2 style={{ margin: '0 0 0.9rem 0', fontSize: '1.02rem', fontWeight: 700 }}>Bank Details</h2>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: '0.85rem' }}>
              <div>
                <label className="form-label">Beneficiary Name <span style={{ color: '#dc2626' }}>*</span></label>
                <select
                  className="form-input"
                  value={beneficiaryId}
                  disabled={beneficiaryOptions.length === 0}
                  onChange={(e) => setBeneficiaryId(e.target.value)}
                >
                  <option value="">
                    {!category || !circleKey
                      ? 'Select the category and circle first'
                      : beneficiaryOptions.length > 0
                        ? 'Select Beneficiary'
                        : 'No beneficiary in Master Data for this circle'}
                  </option>
                  {beneficiaryOptions.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.beneficiaryName} · {b.bankName} ··{b.accountNoLast4}
                    </option>
                  ))}
                </select>
                {getFieldError('beneficiary') && <p style={{ color: '#b91c1c', fontSize: '0.76rem', margin: '4px 0 0' }}>{getFieldError('beneficiary')}</p>}
              </div>

              <div>
                <label className="form-label">Beneficiary Account Number</label>
                <input type="text" className="form-input" readOnly value={selectedBeneficiary ? maskedAccountNo(selectedBeneficiary.accountNoLast4) : ''} placeholder="Auto" />
              </div>

              <div>
                <label className="form-label">IFSC Code</label>
                <input type="text" className="form-input" readOnly value={selectedBeneficiary?.ifsc || ''} placeholder="Auto" />
              </div>

              <div>
                <label className="form-label">Bank Name</label>
                <input type="text" className="form-input" readOnly value={selectedBeneficiary?.bankName || ''} placeholder="Auto" />
              </div>

              <div>
                <label className="form-label">Account Type</label>
                <input type="text" className="form-input" readOnly value={selectedBeneficiary ? accountTypeText(selectedBeneficiary) : ''} placeholder="Auto" />
              </div>
            </div>
          </section>

          {/* Section 4: Pre - Approval Details */}
          <section className="card" style={{ padding: '1.2rem' }}>
            <h2 style={{ margin: '0 0 0.9rem 0', fontSize: '1.02rem', fontWeight: 700 }}>
              Pre - Approval Details {preApprovalMandatory ? <span style={{ color: '#b91c1c', fontSize: '0.86rem' }}>(mandatory *)</span> : null}
            </h2>

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: '0.85rem' }}>
              <div>
                <label className="form-label">Pre-Approved Status</label>
                <select
                  className="form-input"
                  value={preApproved ? 'YES' : 'NO'}
                  disabled={preApprovalMandatory}
                  onChange={(e) => {
                    const yes = e.target.value === 'YES';
                    setPreApproved(yes);
                    if (!yes) setFileErrors((prev) => ({ ...prev, approvalFile: '' }));
                  }}
                >
                  <option value="NO">No</option>
                  <option value="YES">Yes</option>
                </select>
              </div>

              <div>
                <label className="form-label">
                  Pre-Approved Date {preApprovalMandatory && <span style={{ color: '#dc2626' }}>*</span>}
                </label>
                <input
                  type="date"
                  className="form-input"
                  disabled={!preApproved}
                  value={preApprovedDate}
                  onChange={(e) => setPreApprovedDate(e.target.value)}
                />
                {getFieldError('preApprovedDate') && <p style={{ color: '#b91c1c', fontSize: '0.76rem', margin: '4px 0 0' }}>{getFieldError('preApprovedDate')}</p>}
              </div>

              <div>
                <label className="form-label">
                  Pre-Approved Note No {preApproved && <span style={{ color: '#dc2626' }}>*</span>}
                </label>
                <input
                  type="text"
                  className="form-input"
                  maxLength={80}
                  disabled={!preApproved}
                  value={noteNo}
                  onChange={(e) => setNoteNo(e.target.value)}
                  placeholder="Enter note number"
                />
                {getFieldError('noteNo') && <p style={{ color: '#b91c1c', fontSize: '0.76rem', margin: '4px 0 0' }}>{getFieldError('noteNo')}</p>}
              </div>

              <div>
                <label className="form-label">
                  Amount {preApprovalMandatory && <span style={{ color: '#dc2626' }}>*</span>}
                </label>
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  className="form-input"
                  disabled={!preApproved}
                  value={approvalBaseAmount}
                  onChange={(e) => setApprovalBaseAmount(e.target.value)}
                  placeholder="Enter amount"
                />
                {getFieldError('approvalBaseAmount') && <p style={{ color: '#b91c1c', fontSize: '0.76rem', margin: '4px 0 0' }}>{getFieldError('approvalBaseAmount')}</p>}
              </div>

              <div>
                <label className="form-label">GST %</label>
                <select
                  className="form-input"
                  disabled={!preApproved}
                  value={approvalGstPercent}
                  onChange={(e) => setApprovalGstPercent(e.target.value)}
                >
                  <option value="">Select GST %</option>
                  {GST_RATES.map((rate) => (
                    <option key={rate} value={String(rate)}>{rate}%</option>
                  ))}
                </select>
              </div>

              <div>
                <label className="form-label">Amount with GST</label>
                <input type="text" className="form-input" readOnly disabled={!preApproved} value={approvalTotalAmount} placeholder="Amount + GST" />
              </div>

              <div style={{ gridColumn: '1 / -1' }}>
                <label className="form-label">
                  Attach Pre-Approval Document {preApproved && <span style={{ color: '#dc2626' }}>*</span>}{' '}
                  <span style={{ color: 'var(--text-muted)', fontWeight: 400 }}>({approvalFiles.length}/1 · PDF · Max 10 MB)</span>
                </label>
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', flexWrap: 'wrap', padding: '0.65rem 0.85rem', border: '1px dashed var(--border)', borderRadius: '8px', background: preApproved ? '#fff' : '#f8fafc' }}>
                  <label
                    className="btn-secondary"
                    style={{
                      fontSize: '0.8rem',
                      padding: '5px 12px',
                      cursor: !preApproved || approvalFiles.length >= 1 ? 'not-allowed' : 'pointer',
                      opacity: !preApproved || approvalFiles.length >= 1 ? 0.55 : 1,
                    }}
                  >
                    Browse PDF
                    <input
                      type="file"
                      accept=".pdf,application/pdf"
                      hidden
                      disabled={!preApproved || approvalFiles.length >= 1}
                      onChange={handlePickApprovalFile}
                    />
                  </label>
                  {approvalFiles.map((af, idx) => (
                    <span
                      key={idx}
                      style={{
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: '0.4rem',
                        fontSize: '0.8rem',
                        background: '#eff6ff',
                        border: '1px solid #bfdbfe',
                        padding: '4px 10px',
                        borderRadius: '6px',
                      }}
                    >
                      <LucideFileText size={14} />
                      <span>{af.name}</span>
                      <small style={{ color: 'var(--text-muted)' }}>({af.kept ? 'Attached' : formatFileSize(af.size)})</small>
                      <button
                        type="button"
                        onClick={() => setApprovalFiles([])}
                        style={{ background: 'none', border: 0, cursor: 'pointer', color: '#dc2626', padding: 0, display: 'inline-flex' }}
                      >
                        <LucideX size={14} />
                      </button>
                    </span>
                  ))}
                </div>
                {(fileErrors.approvalFile || getFieldError('approvalFile')) && (
                  <p style={{ color: '#b91c1c', fontSize: '0.76rem', margin: '4px 0 0' }}>
                    {fileErrors.approvalFile || getFieldError('approvalFile')}
                  </p>
                )}
              </div>
            </div>
          </section>

          {/* Section 5: Attach Document */}
          <section className="card" style={{ padding: '1.2rem' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.5rem', marginBottom: '0.9rem' }}>
              <h2 style={{ margin: 0, fontSize: '1.02rem', fontWeight: 700 }}>
                Attach Document <span style={{ color: '#dc2626' }}>*</span>
              </h2>
              <span style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
                {documents.length}/{MAX_FILES} · PDF · at least 1 · up to 10 · 10 MB each
              </span>
            </div>

            <input
              ref={slotInputRef}
              type="file"
              accept=".pdf,application/pdf"
              hidden
              onChange={handlePickSlotFile}
            />

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(230px, 1fr))', gap: '0.75rem' }}>
              {documentBoxes.map((box, idx) => {
                const label = box.name || (idx > 0 && !box.item ? 'Add other' : `Document ${idx + 1}`);
                const isReq = box.required && (namedDocuments.length > 0 || idx === 0);
                const filled = Boolean(box.item);
                return (
                  <div
                    key={`${box.name}_${idx}`}
                    role="button"
                    tabIndex={0}
                    onClick={() => {
                      slotTargetRef.current = box;
                      if (slotInputRef.current) {
                        slotInputRef.current.multiple = !box.name && !box.item;
                        slotInputRef.current.click();
                      }
                    }}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        slotTargetRef.current = box;
                        if (slotInputRef.current) {
                          slotInputRef.current.multiple = !box.name && !box.item;
                          slotInputRef.current.click();
                        }
                      }
                    }}
                    style={{
                      border: `1px ${filled ? 'solid #93c5fd' : 'dashed var(--border)'}`,
                      background: filled ? '#eff6ff' : '#f8fafc',
                      borderRadius: '10px',
                      padding: '0.85rem',
                      cursor: 'pointer',
                      display: 'flex',
                      flexDirection: 'column',
                      gap: '0.4rem',
                      justifyContent: 'space-between',
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'flex-start', gap: '0.5rem' }}>
                      <LucideFileText size={18} color={filled ? '#1d4ed8' : '#64748b'} style={{ flexShrink: 0, marginTop: '2px' }} />
                      <div style={{ fontSize: '0.82rem', fontWeight: 600, color: 'var(--text-main)' }}>
                        {label} {isReq && <span style={{ color: '#dc2626' }}>*</span>}
                      </div>
                    </div>

                    {filled ? (
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '0.5rem', fontSize: '0.76rem' }}>
                        <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', color: '#1e3a8a' }} title={box.item.fileName}>
                          {box.item.fileName} ({box.item.kept ? 'Attached' : formatFileSize(box.item.size)})
                        </span>
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            setDocuments((prev) => prev.filter((_, i) => i !== box.itemIndex));
                            setFileErrors((prev) => ({ ...prev, documents: '' }));
                          }}
                          style={{ background: 'none', border: 0, color: '#dc2626', fontSize: '0.75rem', fontWeight: 600, cursor: 'pointer', padding: 0 }}
                        >
                          Remove
                        </button>
                      </div>
                    ) : (
                      <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>+ Click to add PDF</div>
                    )}
                  </div>
                );
              })}
            </div>

            {(fileErrors.documents || getFieldError('documents')) && (
              <p style={{ color: '#b91c1c', fontSize: '0.78rem', margin: '0.6rem 0 0' }}>
                {fileErrors.documents || getFieldError('documents')}
              </p>
            )}
          </section>

          {/* Footer Actions */}
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.65rem', flexWrap: 'wrap', paddingBottom: '1rem' }}>
            <button type="button" className="btn-secondary" onClick={() => navigate('/billing/status')}>
              Cancel
            </button>
            {(!routeClaimId || editingDraft) && (
              <button type="button" className="btn-secondary" disabled={saving} onClick={() => handleSubmit(true)} style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
                <LucideSave size={15} />
                {saving ? 'Saving...' : 'Save as Draft'}
              </button>
            )}
            <button type="submit" className="btn-primary" disabled={saving} style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
              <LucideCheckCircle2 size={15} />
              {uploadProgress
                ? `Uploading files ${uploadProgress}...`
                : saving
                  ? routeClaimId
                    ? 'Saving...'
                    : 'Submitting...'
                  : rejectedNote
                    ? 'Resubmit Claim'
                    : editingDraft
                      ? 'Submit for Approval'
                      : routeClaimId
                        ? 'Update Claim'
                        : 'Submit'}
            </button>
          </div>
        </form>
      )}

      {/* Bulk Upload Modal for Active Category */}
      {bulkOpen && (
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
          <div className="card" style={{ width: '100%', maxWidth: '580px', padding: '1.35rem' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.9rem' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                <LucideFileSpreadsheet size={20} color="var(--primary)" />
                <h2 style={{ margin: 0, fontSize: '1.08rem', fontWeight: 700 }}>
                  Bulk Upload — {category || lockedTab?.label}
                </h2>
              </div>
              <button type="button" className="btn-secondary" onClick={() => setBulkOpen(false)} style={{ padding: '4px' }}>
                <LucideX size={16} />
              </button>
            </div>

            <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)', marginTop: 0 }}>
              Download the {category || lockedTab?.label} Excel template with category-specific columns and validations, fill rows, and upload back to NetInfra.
            </p>

            <div style={{ marginBottom: '1rem' }}>
              <button
                type="button"
                className="btn-secondary"
                disabled={bulkDownloading}
                onClick={handleBulkTemplateDownload}
                style={{ display: 'inline-flex', alignItems: 'center', gap: '0.4rem' }}
              >
                <LucideDownload size={15} />
                {bulkDownloading ? 'Downloading...' : 'Download Excel Template'}
              </button>
            </div>

            <form onSubmit={handleBulkUploadSubmit}>
              <div style={{ marginBottom: '0.9rem' }}>
                <label className="form-label">Filled Workbook (.xlsx / .xls)</label>
                <input
                  type="file"
                  accept=".xlsx,.xls"
                  className="form-input"
                  onChange={(e) => setBulkFile(e.target.files?.[0] || null)}
                />
              </div>
              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.5rem' }}>
                <button type="button" className="btn-secondary" onClick={() => setBulkOpen(false)}>Close</button>
                <button type="submit" className="btn-primary" disabled={!bulkFile || bulkUploading}>
                  {bulkUploading ? 'Uploading...' : 'Upload Workbook'}
                </button>
              </div>
            </form>

            {bulkResult && (
              <pre style={{ marginTop: '0.9rem', background: '#f8fafc', padding: '0.75rem', borderRadius: '8px', fontSize: '0.76rem', overflowX: 'auto' }}>
                {JSON.stringify(bulkResult, null, 2)}
              </pre>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
