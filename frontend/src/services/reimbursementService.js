import api from './api';

const NETINFRA_TOKEN_STORAGE_KEY = 'hero_netinfra_billing_token';
const NETINFRA_USER_STORAGE_KEY = 'hero_netinfra_billing_user';

export const getNetInfraHeaders = () => {
  const tok = sessionStorage.getItem(NETINFRA_TOKEN_STORAGE_KEY);
  return tok ? { 'X-NetInfra-Token': tok } : {};
};

const withNetInfra = (config = {}) => ({
  ...config,
  headers: {
    ...(config.headers || {}),
    ...getNetInfraHeaders(),
  },
});

const triggerBlobDownload = (blobData, filename) => {
  const blob = blobData instanceof Blob ? blobData : new Blob([blobData]);
  const url = window.URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => window.URL.revokeObjectURL(url), 1000);
};

export const reimbursementService = {
  // --- Session & Auth (Folder 1: Login) ---
  getStoredSession: () => {
    try {
      const token = sessionStorage.getItem(NETINFRA_TOKEN_STORAGE_KEY);
      const rawUser = sessionStorage.getItem(NETINFRA_USER_STORAGE_KEY);
      return {
        hasUserToken: Boolean(token),
        user: rawUser ? JSON.parse(rawUser) : null,
      };
    } catch {
      return { hasUserToken: false, user: null };
    }
  },

  loginNetInfra: async ({ phoneNumber, password }) => {
    const res = await api.post('/billing/auth/login', { phoneNumber, password });
    const payload = res?.data || {};
    const accessToken = payload.accessToken || payload.token || payload.access_token;
    if (accessToken) {
      sessionStorage.setItem(NETINFRA_TOKEN_STORAGE_KEY, accessToken);
      sessionStorage.setItem(
        NETINFRA_USER_STORAGE_KEY,
        JSON.stringify({
          phoneNumber,
          name: payload.name || payload.user?.name || phoneNumber,
          role: payload.role || payload.user?.role || '',
          enterpriseId: payload.enterpriseId || '',
        }),
      );
    }
    return res;
  },

  clearNetInfraSession: () => {
    sessionStorage.removeItem(NETINFRA_TOKEN_STORAGE_KEY);
    sessionStorage.removeItem(NETINFRA_USER_STORAGE_KEY);
  },

  getAuthStatus: () => api.get('/billing/auth/status', withNetInfra()),

  // --- Locations Helper ---
  getLocationsHierarchy: (refresh = false) =>
    api.get('/billing/locations/hierarchy', withNetInfra({ params: refresh ? { refresh: 'true' } : {} })),

  getLocationMaster: () =>
    api.get('/billing/locations/master', withNetInfra()),

  getLocationSnapshotByBlock: (blockId) =>
    api.get(`/billing/locations/snapshot/${encodeURIComponent(blockId)}`, withNetInfra()),

  // --- Catalog & Views (Folder 3) ---
  getCatalog: () => api.get('/billing/reimbursement/catalog', withNetInfra()),
  getGstStates: () => api.get('/billing/views/gst-states', withNetInfra()),
  getItemCategories: () => api.get('/billing/views/item-categories', withNetInfra()),

  // --- Masters (Folder 2) ---
  listMasters: (slug, params = { includeInactive: true }) =>
    api.get(`/billing/masters/${encodeURIComponent(slug)}`, withNetInfra({ params })),

  getMaster: (slug, id) =>
    api.get(`/billing/masters/${encodeURIComponent(slug)}/${encodeURIComponent(id)}`, withNetInfra()),

  createMaster: (slug, payload) =>
    api.post(`/billing/masters/${encodeURIComponent(slug)}`, payload, withNetInfra()),

  updateMaster: (slug, id, payload) =>
    api.put(`/billing/masters/${encodeURIComponent(slug)}/${encodeURIComponent(id)}`, payload, withNetInfra()),

  activateMaster: (slug, id) =>
    api.patch(`/billing/masters/${encodeURIComponent(slug)}/${encodeURIComponent(id)}/activate`, {}, withNetInfra()),

  deactivateMaster: (slug, id) =>
    api.patch(`/billing/masters/${encodeURIComponent(slug)}/${encodeURIComponent(id)}/deactivate`, {}, withNetInfra()),

  setDefaultBankAccount: (id) =>
    api.patch(`/billing/masters/bank-accounts/${encodeURIComponent(id)}/actions/set-default`, {}, withNetInfra()),

  deleteMaster: (slug, id) =>
    api.delete(`/billing/masters/${encodeURIComponent(slug)}/${encodeURIComponent(id)}`, withNetInfra()),

  // --- Reimbursement Claims (Folder 4) ---
  listClaims: ({ page = 0, size = 20, categoryCode = '', subCategoryCode = '', status = '', ...extraFilters } = {}) => {
    const params = { page, size };
    if (categoryCode !== undefined) params['filters[categoryCode]'] = categoryCode;
    if (subCategoryCode) params['filters[subCategoryCode]'] = subCategoryCode;
    if (status !== undefined) params['filters[status]'] = status;
    Object.entries(extraFilters).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') {
        params[k.startsWith('filters[') ? k : `filters[${k}]`] = v;
      }
    });
    return api.get('/reimbursements/', withNetInfra({ params }));
  },

  exportClaims: async (filters = {}) => {
    const params = {};
    Object.entries(filters).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') {
        params[k.startsWith('filters[') ? k : `filters[${k}]`] = v;
      }
    });
    const blob = await api.get('/reimbursements/export', withNetInfra({ params, responseType: 'blob' }));
    triggerBlobDownload(blob, `reimbursement_claims_${new Date().toISOString().slice(0, 10)}.xlsx`);
  },

  getClaim: (claimId) => api.get(`/reimbursements/${encodeURIComponent(claimId)}`, withNetInfra()),

  getPaidEarlier: (params = {}) => api.get('/reimbursements/paid-earlier', withNetInfra({ params })),

  getUploadUrl: ({ fileName, contentType, sizeBytes }) =>
    api.post('/reimbursements/upload-url', { fileName, contentType, sizeBytes }, withNetInfra()),

  uploadClaimFile: async (file) => {
    const inferredType = file.type || (String(file.name || '').toLowerCase().endsWith('.pdf') ? 'application/pdf' : 'application/octet-stream');
    const meta = {
      fileName: file.name,
      contentType: inferredType,
      sizeBytes: file.size || 0,
    };
    const res = await api.post('/reimbursements/upload-url', meta, withNetInfra());
    const data = res?.data || res || {};
    const uploadUrl = data.uploadUrl || data.url || data.presignedUrl;
    const storedPath = data.path || data.fileKey || data.key || data.s3Key || data.filePath || file.name;

    if (uploadUrl) {
      const formData = new FormData();
      formData.append('uploadUrl', uploadUrl);
      formData.append('file', file);
      await api.post('/reimbursements/upload-proxy', formData, {
        headers: {
          ...getNetInfraHeaders(),
          'Content-Type': 'multipart/form-data',
        },
      });
    }
    return {
      path: storedPath,
      fileName: file.name,
      uploadedAt: new Date().toISOString(),
      contentType: meta.contentType,
      sizeBytes: meta.sizeBytes,
      raw: data,
    };
  },

  createClaim: (payload) => api.post('/reimbursements/', payload, withNetInfra()),

  updateClaim: (claimId, payload) =>
    api.put(`/reimbursements/${encodeURIComponent(claimId)}`, payload, withNetInfra()),

  deleteClaim: (claimId) =>
    api.delete(`/reimbursements/${encodeURIComponent(claimId)}`, withNetInfra()),

  getDocumentUrl: (claimId, kind, index = 0) =>
    api.get(`/reimbursements/${encodeURIComponent(claimId)}/documents/${encodeURIComponent(kind)}/${index}`, withNetInfra()),

  downloadCombinedDocuments: async (claimId) => {
    const blob = await api.get(
      `/reimbursements/${encodeURIComponent(claimId)}/documents/combined`,
      withNetInfra({ responseType: 'blob' }),
    );
    triggerBlobDownload(blob, `claim_${claimId}_combined.pdf`);
  },

  // --- Approvals / My Action (Folder 5) ---
  listApprovals: () => api.get('/reimbursements/approvals', withNetInfra()),

  approveClaim: (claimId, payload) =>
    api.post(`/reimbursements/${encodeURIComponent(claimId)}/approve`, payload, withNetInfra()),

  rejectClaim: (claimId, payload) =>
    api.post(`/reimbursements/${encodeURIComponent(claimId)}/reject`, payload, withNetInfra()),

  // --- Bulk Upload (Folder 6) ---
  downloadBulkTemplate: async (category) => {
    const blob = await api.get(
      '/reimbursements/bulk/template',
      withNetInfra({ params: { category }, responseType: 'blob' }),
    );
    const safeCat = String(category || 'claims').replace(/[^a-z0-9_-]+/gi, '_').toLowerCase();
    triggerBlobDownload(blob, `reimbursement_template_${safeCat}.xlsx`);
  },

  uploadBulkClaims: (category, file) => {
    const formData = new FormData();
    formData.append('file', file);
    return api.post('/reimbursements/bulk', formData, {
      params: { category },
      headers: {
        ...getNetInfraHeaders(),
        'Content-Type': 'multipart/form-data',
      },
    });
  },

  // --- Invoices (Folder 7) ---
  listInvoices: () => api.get('/invoices/', withNetInfra()),

  getEligibleClaims: (invoiceId = '') =>
    api.get('/invoices/claims', withNetInfra({ params: invoiceId ? { invoiceId } : { invoiceId: '' } })),

  getInvoice: (invoiceId) => api.get(`/invoices/${encodeURIComponent(invoiceId)}`, withNetInfra()),

  createInvoice: (payload) => api.post('/invoices/', payload, withNetInfra()),

  updateInvoice: (invoiceId, payload) =>
    api.put(`/invoices/${encodeURIComponent(invoiceId)}`, payload, withNetInfra()),

  submitInvoice: (invoiceId) =>
    api.post(`/invoices/${encodeURIComponent(invoiceId)}/submit`, {}, withNetInfra()),
};
