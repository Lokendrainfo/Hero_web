import React, { useEffect, useState } from 'react';
import {
  LucideDownload,
  LucideUpload,
  LucideFileSpreadsheet,
  LucideCheckCircle2,
  LucideAlertCircle,
} from 'lucide-react';
import '../../styles/components.css';
import { reimbursementService } from '../../services/reimbursementService';
import { useToast } from '../../context/ToastContext';
import { NetInfraSessionBar } from './NetInfraSessionBar';

export const ReimbursementBulkPage = () => {
  const { showToast } = useToast();
  const [categories, setCategories] = useState([]);
  const [selectedCategory, setSelectedCategory] = useState('');
  const [selectedFile, setSelectedFile] = useState(null);
  const [downloading, setDownloading] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadResult, setUploadResult] = useState(null);
  const [uploadError, setUploadError] = useState('');

  const loadCategories = async () => {
    try {
      const [catRes, catalogRes] = await Promise.allSettled([
        reimbursementService.listMasters('categories', { includeInactive: false }),
        reimbursementService.getCatalog(),
      ]);
      const names = new Set();
      if (catRes.status === 'fulfilled') {
        const list = Array.isArray(catRes.value?.data) ? catRes.value.data : catRes.value?.data?.content || [];
        list.forEach((c) => c.name && names.add(c.name));
      }
      if (catalogRes.status === 'fulfilled') {
        const items = catalogRes.value?.data?.items || [];
        items.forEach((it) => it.category && names.add(it.category));
      }
      const arr = Array.from(names);
      setCategories(arr);
      if (arr.length > 0 && !selectedCategory) {
        setSelectedCategory(arr[0]);
      }
    } catch {
      // handled silently
    }
  };

  useEffect(() => {
    loadCategories();
  }, []);

  const handleDownloadTemplate = async () => {
    if (!selectedCategory) {
      showToast('Please select a reimbursement category first.', 'error');
      return;
    }
    setDownloading(true);
    try {
      await reimbursementService.downloadBulkTemplate(selectedCategory);
      showToast(`Downloaded bulk template for ${selectedCategory}.`, 'success');
    } catch (err) {
      showToast(err?.message || 'Failed to download bulk template.', 'error');
    } finally {
      setDownloading(false);
    }
  };

  const handleUpload = async (e) => {
    e.preventDefault();
    if (!selectedCategory) {
      showToast('Please select a category.', 'error');
      return;
    }
    if (!selectedFile) {
      showToast('Please choose a filled Excel (.xlsx) file to upload.', 'error');
      return;
    }
    setUploading(true);
    setUploadError('');
    setUploadResult(null);
    try {
      const res = await reimbursementService.uploadBulkClaims(selectedCategory, selectedFile);
      setUploadResult(res?.data || res);
      showToast('Bulk upload processed.', 'success');
    } catch (err) {
      const msg = err?.message || 'Bulk upload failed.';
      setUploadError(msg);
      showToast(msg, 'error');
    } finally {
      setUploading(false);
    }
  };

  return (
    <div className="page-container">
      <div className="page-header" style={{ marginBottom: '1rem' }}>
        <h1 className="page-title">Reimbursements — Bulk Upload</h1>
        <p className="page-subtitle">
          Download category Excel templates and upload batch reimbursement claims (`/api/reimbursements/bulk`)
        </p>
      </div>

      <NetInfraSessionBar onSessionChange={loadCategories} />

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: '1rem' }}>
        {/* Step 1: Download Template */}
        <div className="card" style={{ padding: '1.25rem' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.75rem' }}>
            <LucideFileSpreadsheet size={20} color="var(--primary)" />
            <h3 style={{ margin: 0, fontSize: '1rem' }}>Step 1: Download Category Template</h3>
          </div>
          <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)', marginTop: 0 }}>
            Each NetInfra category has its own Excel column rules, location level, and validation sheets (`Claims`, `Instructions`, `Catalog`, `Lists`).
          </p>

          <div style={{ marginBottom: '1rem' }}>
            <label className="form-label">Category</label>
            <select
              className="form-input"
              value={selectedCategory}
              onChange={(e) => setSelectedCategory(e.target.value)}
            >
              <option value="">Select Category</option>
              {categories.map((cat) => (
                <option key={cat} value={cat}>{cat}</option>
              ))}
            </select>
          </div>

          <button
            type="button"
            className="btn-primary"
            disabled={!selectedCategory || downloading}
            onClick={handleDownloadTemplate}
            style={{ display: 'inline-flex', alignItems: 'center', gap: '0.4rem' }}
          >
            <LucideDownload size={16} />
            {downloading ? 'Downloading Template...' : 'Download Excel Template'}
          </button>
        </div>

        {/* Step 2: Upload Filled Template */}
        <div className="card" style={{ padding: '1.25rem' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.75rem' }}>
            <LucideUpload size={20} color="var(--primary)" />
            <h3 style={{ margin: 0, fontSize: '1rem' }}>Step 2: Upload Filled Excel Workbook</h3>
          </div>
          <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)', marginTop: 0 }}>
            Select the category matching your workbook and upload `.xlsx` (`POST /api/reimbursements/bulk?category=...`).
          </p>

          <form onSubmit={handleUpload}>
            <div style={{ marginBottom: '1rem' }}>
              <label className="form-label">Workbook File (.xlsx)</label>
              <input
                type="file"
                accept=".xlsx,.xls"
                className="form-input"
                onChange={(e) => setSelectedFile(e.target.files?.[0] || null)}
              />
            </div>

            <button
              type="submit"
              className="btn-primary"
              disabled={!selectedCategory || !selectedFile || uploading}
              style={{ display: 'inline-flex', alignItems: 'center', gap: '0.4rem' }}
            >
              <LucideUpload size={16} />
              {uploading ? 'Uploading Workbook...' : 'Upload Bulk Claims'}
            </button>
          </form>
        </div>
      </div>

      {uploadError && (
        <div className="card" style={{ marginTop: '1rem', padding: '0.9rem 1rem', borderColor: '#fecaca', background: '#fef2f2', color: '#991b1b', display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
          <LucideAlertCircle size={18} />
          <span>{uploadError}</span>
        </div>
      )}

      {uploadResult && (
        <div className="card" style={{ marginTop: '1rem', padding: '1rem', borderColor: '#a7f3d0', background: '#ecfdf5' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', color: '#065f46', fontWeight: 700, marginBottom: '0.5rem' }}>
            <LucideCheckCircle2 size={18} />
            <span>Bulk Upload Response</span>
          </div>
          <pre style={{ margin: 0, fontSize: '0.78rem', overflowX: 'auto', background: '#ffffff', padding: '0.75rem', borderRadius: '6px', border: '1px solid #d1fae5' }}>
            {JSON.stringify(uploadResult, null, 2)}
          </pre>
        </div>
      )}
    </div>
  );
};
