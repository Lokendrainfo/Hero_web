import React, { useCallback, useEffect, useState } from 'react';
import {
  LucideAlertCircle,
  LucideCheckCircle2,
  LucideEye,
  LucideEyeOff,
  LucideRefreshCw,
  LucideSave,
  LucideSend,
  LucideServer,
  LucideShieldCheck,
} from 'lucide-react';
import { reportSchedulerService } from '../../services/reportSchedulerService';
import { extractErrorMessage } from '../../services/api';
import { useAuth } from '../../hooks/useAuth';
import { useToast } from '../../context/ToastContext';

const SMTP_PRESETS = [
  { label: 'Gmail (587 TLS)', smtp_host: 'smtp.gmail.com', smtp_port: 587, encryption: 'TLS' },
  { label: 'Microsoft 365 (587 TLS)', smtp_host: 'smtp.office365.com', smtp_port: 587, encryption: 'TLS' },
  { label: 'AWS SES (587 TLS)', smtp_host: 'email-smtp.ap-south-1.amazonaws.com', smtp_port: 587, encryption: 'TLS' },
  { label: 'Zoho Mail (465 SSL)', smtp_host: 'smtp.zoho.in', smtp_port: 465, encryption: 'SSL' },
];

const EMPTY_FORM = {
  name: 'Primary SMTP',
  is_active: true,
  smtp_host: '',
  smtp_port: 587,
  encryption: 'TLS',
  username: '',
  password: '',
  clear_password: false,
  from_email: 'noreply@hero.pramaanu.co.in',
  from_name: 'HERO Portal Reports',
  reply_to_email: '',
  timeout_seconds: 15,
};

export const SmtpConfigPanel = () => {
  const { user, isAdmin, hasPermission } = useAuth();
  const toastCtx = useToast();
  const showToast = toastCtx?.showToast;
  const canEdit = isAdmin || hasPermission('settings.manage');

  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [hasSavedPassword, setHasSavedPassword] = useState(false);
  const [transportStatus, setTransportStatus] = useState(null);
  const [metaInfo, setMetaInfo] = useState({
    last_tested_at: null,
    last_test_status: 'UNTESTED',
    last_test_error: '',
    updated_at: null,
    updated_by_name: '',
  });
  const [form, setForm] = useState(EMPTY_FORM);
  const [testEmail, setTestEmail] = useState(user?.email || '');
  const [banner, setBanner] = useState(null);

  const applyServerData = useCallback((payload) => {
    const cfg = payload?.config || {};
    setForm({
      name: cfg.name || 'Primary SMTP',
      is_active: cfg.is_active !== false,
      smtp_host: cfg.smtp_host || '',
      smtp_port: cfg.smtp_port || 587,
      encryption: cfg.encryption || 'TLS',
      username: cfg.username || '',
      password: '',
      clear_password: false,
      from_email: cfg.from_email || 'noreply@hero.pramaanu.co.in',
      from_name: cfg.from_name || 'HERO Portal Reports',
      reply_to_email: cfg.reply_to_email || '',
      timeout_seconds: cfg.timeout_seconds || 15,
    });
    setHasSavedPassword(Boolean(cfg.has_password));
    setTransportStatus(payload?.transport_status || null);
    setMetaInfo({
      last_tested_at: cfg.last_tested_at || null,
      last_test_status: cfg.last_test_status || 'UNTESTED',
      last_test_error: cfg.last_test_error || '',
      updated_at: cfg.updated_at || null,
      updated_by_name: cfg.updated_by_name || '',
    });
  }, []);

  const loadConfig = useCallback(async () => {
    setLoading(true);
    try {
      const res = await reportSchedulerService.getSmtpConfig();
      const data = res?.data || res || {};
      applyServerData(data);
    } catch (err) {
      const msg = extractErrorMessage(err) || 'Failed to load SMTP configuration';
      setBanner({ type: 'error', text: msg });
    } finally {
      setLoading(false);
    }
  }, [applyServerData]);

  useEffect(() => {
    loadConfig();
  }, [loadConfig]);

  useEffect(() => {
    if (!testEmail && user?.email) {
      setTestEmail(user.email);
    }
  }, [user?.email, testEmail]);

  const handleFieldChange = (field, value) => {
    setForm((prev) => {
      const next = { ...prev, [field]: value };
      if (field === 'encryption') {
        if (value === 'SSL' && (prev.smtp_port === 587 || prev.smtp_port === 25)) {
          next.smtp_port = 465;
        } else if (value === 'TLS' && prev.smtp_port === 465) {
          next.smtp_port = 587;
        }
      }
      if (field === 'password' && value) {
        next.clear_password = false;
      }
      return next;
    });
  };

  const applyPreset = (preset) => {
    setForm((prev) => ({
      ...prev,
      smtp_host: preset.smtp_host,
      smtp_port: preset.smtp_port,
      encryption: preset.encryption,
    }));
  };

  const buildPayload = () => ({
    name: form.name,
    is_active: Boolean(form.is_active),
    smtp_host: form.smtp_host.trim(),
    smtp_port: Number(form.smtp_port) || 587,
    encryption: form.encryption,
    username: form.username.trim(),
    password: form.password,
    clear_password: Boolean(form.clear_password),
    from_email: form.from_email.trim(),
    from_name: form.from_name.trim(),
    reply_to_email: form.reply_to_email.trim(),
    timeout_seconds: Number(form.timeout_seconds) || 15,
  });

  const handleSave = async (e) => {
    e.preventDefault();
    if (!canEdit) return;
    setSaving(true);
    setBanner(null);
    try {
      const res = await reportSchedulerService.saveSmtpConfig(buildPayload());
      const data = res?.data || res || {};
      applyServerData(data);
      const msg = res?.message || 'SMTP configuration saved successfully.';
      setBanner({ type: 'success', text: msg });
      if (showToast) showToast(msg, 'success');
    } catch (err) {
      const msg = extractErrorMessage(err) || 'Could not save SMTP configuration.';
      setBanner({ type: 'error', text: msg });
      if (showToast) showToast(msg, 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleTest = async () => {
    if (!canEdit) return;
    setTesting(true);
    setBanner(null);
    try {
      const res = await reportSchedulerService.testSmtpConfig({
        ...buildPayload(),
        test_email: testEmail.trim(),
      });
      const data = res?.data || res || {};
      if (data?.config) {
        setMetaInfo((prev) => ({
          ...prev,
          last_tested_at: data.config.last_tested_at,
          last_test_status: data.config.last_test_status,
          last_test_error: data.config.last_test_error || '',
        }));
      } else {
        setMetaInfo((prev) => ({
          ...prev,
          last_tested_at: new Date().toISOString(),
          last_test_status: 'SUCCESS',
          last_test_error: '',
        }));
      }
      if (data?.transport_status) setTransportStatus(data.transport_status);
      const msg = res?.message || data?.test_result?.message || 'SMTP connection verified.';
      setBanner({ type: 'success', text: msg });
      if (showToast) showToast(msg, 'success');
    } catch (err) {
      const msg = extractErrorMessage(err) || 'SMTP test failed.';
      setMetaInfo((prev) => ({
        ...prev,
        last_tested_at: new Date().toISOString(),
        last_test_status: 'FAILED',
        last_test_error: msg,
      }));
      setBanner({ type: 'error', text: msg });
      if (showToast) showToast(msg, 'error');
    } finally {
      setTesting(false);
    }
  };

  const sourceMeta = (() => {
    const src = transportStatus?.effective_source;
    if (src === 'DATABASE') return { bg: '#dcfce7', color: '#166534', label: 'Database SMTP Active' };
    if (src === 'ENVIRONMENT') return { bg: '#dbeafe', color: '#1e40af', label: 'Environment (.env) SMTP Active' };
    return { bg: '#fef3c7', color: '#92400e', label: 'Local File Outbox Fallback (SMTP Not Configured)' };
  })();

  const testBadge = (() => {
    if (metaInfo.last_test_status === 'SUCCESS') return { bg: '#dcfce7', color: '#166534', label: 'Verified' };
    if (metaInfo.last_test_status === 'FAILED') return { bg: '#fee2e2', color: '#991b1b', label: 'Last Test Failed' };
    return { bg: '#e2e8f0', color: '#334155', label: 'Not Tested Yet' };
  })();

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12, marginBottom: 16 }}>
        <div>
          <h2 style={{ margin: 0, fontSize: '1.15rem', fontWeight: 700, color: '#0f172a', display: 'flex', alignItems: 'center', gap: 8 }}>
            <LucideServer size={18} /> Outgoing SMTP Configuration
          </h2>
          <p style={{ margin: '2px 0 0', fontSize: '0.84rem', color: 'var(--text-muted)' }}>
            Configure the outgoing mail server used by Report Email Scheduler and automated dispatches
          </p>
        </div>
        <button type="button" className="btn-secondary" onClick={loadConfig} disabled={loading}>
          <LucideRefreshCw size={14} /> Refresh
        </button>
      </div>

      {/* Status Bar */}
      <div
        className="app-card"
        style={{
          padding: '12px 16px',
          marginBottom: 16,
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          flexWrap: 'wrap',
          gap: 10,
          background: '#f8fafc',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
          <span style={{ fontSize: '0.78rem', fontWeight: 700, padding: '3px 10px', borderRadius: 999, background: sourceMeta.bg, color: sourceMeta.color }}>
            {sourceMeta.label}
          </span>
          <span style={{ fontSize: '0.78rem', fontWeight: 700, padding: '3px 10px', borderRadius: 999, background: testBadge.bg, color: testBadge.color }}>
            {testBadge.label}
          </span>
        </div>
        <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)', display: 'flex', alignItems: 'center', gap: 6 }}>
          <LucideShieldCheck size={14} />
          Credentials are encrypted at rest
        </div>
      </div>

      {banner && (
        <div
          className="app-card"
          style={{
            padding: '10px 14px',
            marginBottom: 16,
            borderLeft: `4px solid ${banner.type === 'error' ? '#dc2626' : '#16a34a'}`,
            background: banner.type === 'error' ? '#fef2f2' : '#f0fdf4',
            color: banner.type === 'error' ? '#991b1b' : '#166534',
            display: 'flex',
            alignItems: 'center',
            gap: 8,
            fontSize: '0.85rem',
            fontWeight: 500,
          }}
        >
          {banner.type === 'error' ? <LucideAlertCircle size={16} /> : <LucideCheckCircle2 size={16} />}
          <span>{banner.text}</span>
        </div>
      )}

      {loading ? (
        <div className="app-card" style={{ padding: 24, textAlign: 'center', color: 'var(--text-muted)' }}>
          Loading SMTP settings…
        </div>
      ) : (
        <form onSubmit={handleSave} style={{ display: 'grid', gap: 16 }}>
          {/* Quick Provider Presets & Enable Toggle */}
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
            <label style={{ display: 'inline-flex', alignItems: 'center', gap: 8, fontWeight: 600, fontSize: '0.9rem', cursor: canEdit ? 'pointer' : 'default' }}>
              <input
                type="checkbox"
                checked={form.is_active}
                disabled={!canEdit}
                onChange={(e) => handleFieldChange('is_active', e.target.checked)}
              />
              Enable custom SMTP configuration
            </label>

            {canEdit && (
              <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                <span style={{ fontSize: '0.76rem', color: 'var(--text-muted)', fontWeight: 600 }}>Quick Presets:</span>
                {SMTP_PRESETS.map((p) => (
                  <button
                    key={p.label}
                    type="button"
                    className="btn-secondary"
                    style={{ fontSize: '0.74rem', padding: '4px 10px' }}
                    onClick={() => applyPreset(p)}
                  >
                    {p.label}
                  </button>
                ))}
              </div>
            )}
          </div>

          {/* Server Settings Grid */}
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 14 }}>
            <div>
              <label className="field-label" htmlFor="smtp-host">SMTP Host *</label>
              <input
                id="smtp-host"
                type="text"
                className="field-input"
                placeholder="e.g. smtp.gmail.com"
                value={form.smtp_host}
                disabled={!canEdit}
                onChange={(e) => handleFieldChange('smtp_host', e.target.value)}
              />
            </div>

            <div>
              <label className="field-label" htmlFor="smtp-port">SMTP Port *</label>
              <input
                id="smtp-port"
                type="number"
                min={1}
                max={65535}
                className="field-input"
                value={form.smtp_port}
                disabled={!canEdit}
                onChange={(e) => handleFieldChange('smtp_port', e.target.value)}
              />
            </div>

            <div>
              <label className="field-label" htmlFor="smtp-encryption">Encryption *</label>
              <select
                id="smtp-encryption"
                className="field-input"
                value={form.encryption}
                disabled={!canEdit}
                onChange={(e) => handleFieldChange('encryption', e.target.value)}
              >
                <option value="TLS">STARTTLS (Recommended - Port 587)</option>
                <option value="SSL">SSL / TLS (Port 465)</option>
                <option value="NONE">None (Unencrypted - Port 25)</option>
              </select>
            </div>

            <div>
              <label className="field-label" htmlFor="smtp-timeout">Connection Timeout (sec)</label>
              <input
                id="smtp-timeout"
                type="number"
                min={3}
                max={120}
                className="field-input"
                value={form.timeout_seconds}
                disabled={!canEdit}
                onChange={(e) => handleFieldChange('timeout_seconds', e.target.value)}
              />
            </div>
          </div>

          {/* Authentication Grid */}
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 14 }}>
            <div>
              <label className="field-label" htmlFor="smtp-username">SMTP Username</label>
              <input
                id="smtp-username"
                type="text"
                className="field-input"
                placeholder="e.g. alerts@company.com or AKIA..."
                value={form.username}
                disabled={!canEdit}
                autoComplete="off"
                onChange={(e) => handleFieldChange('username', e.target.value)}
              />
            </div>

            <div>
              <label className="field-label" htmlFor="smtp-password">
                SMTP Password / App Password
              </label>
              <div style={{ position: 'relative', display: 'flex', alignItems: 'center' }}>
                <input
                  id="smtp-password"
                  type={showPassword ? 'text' : 'password'}
                  className="field-input"
                  style={{ paddingRight: 38 }}
                  placeholder={hasSavedPassword && !form.clear_password ? '•••••••• (saved — leave blank to keep)' : 'Enter SMTP password or app password'}
                  value={form.password}
                  disabled={!canEdit || form.clear_password}
                  autoComplete="new-password"
                  onChange={(e) => handleFieldChange('password', e.target.value)}
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((v) => !v)}
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                  style={{
                    position: 'absolute',
                    right: 10,
                    background: 'none',
                    border: 'none',
                    cursor: 'pointer',
                    color: 'var(--text-muted)',
                    padding: 4,
                  }}
                >
                  {showPassword ? <LucideEyeOff size={15} /> : <LucideEye size={15} />}
                </button>
              </div>
              {hasSavedPassword && canEdit && (
                <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, marginTop: 6, fontSize: '0.76rem', color: 'var(--text-muted)', cursor: 'pointer' }}>
                  <input
                    type="checkbox"
                    checked={form.clear_password}
                    onChange={(e) => handleFieldChange('clear_password', e.target.checked)}
                  />
                  Clear existing saved password
                </label>
              )}
            </div>
          </div>

          {/* Sender Identity Grid */}
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 14 }}>
            <div>
              <label className="field-label" htmlFor="smtp-from-name">Sender Display Name</label>
              <input
                id="smtp-from-name"
                type="text"
                className="field-input"
                placeholder="HERO Portal Reports"
                value={form.from_name}
                disabled={!canEdit}
                onChange={(e) => handleFieldChange('from_name', e.target.value)}
              />
            </div>

            <div>
              <label className="field-label" htmlFor="smtp-from-email">Sender (From) Email *</label>
              <input
                id="smtp-from-email"
                type="email"
                className="field-input"
                placeholder="noreply@hero.pramaanu.co.in"
                value={form.from_email}
                disabled={!canEdit}
                onChange={(e) => handleFieldChange('from_email', e.target.value)}
              />
            </div>

            <div>
              <label className="field-label" htmlFor="smtp-reply-to">Reply-To Email (Optional)</label>
              <input
                id="smtp-reply-to"
                type="email"
                className="field-input"
                placeholder="support@company.com"
                value={form.reply_to_email}
                disabled={!canEdit}
                onChange={(e) => handleFieldChange('reply_to_email', e.target.value)}
              />
            </div>
          </div>

          {/* Save & Test Bar */}
          {canEdit && (
            <div
              className="app-card"
              style={{
                padding: '14px 16px',
                background: '#f8fafc',
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                flexWrap: 'wrap',
                gap: 12,
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', flex: '1 1 320px' }}>
                <input
                  type="email"
                  className="field-input"
                  style={{ maxWidth: 280 }}
                  placeholder="Recipient email for live test (optional)"
                  value={testEmail}
                  onChange={(e) => setTestEmail(e.target.value)}
                />
                <button
                  type="button"
                  className="btn-secondary"
                  disabled={testing || saving || !form.smtp_host.trim()}
                  onClick={handleTest}
                >
                  <LucideSend size={14} /> {testing ? 'Testing SMTP…' : (testEmail.trim() ? 'Send Test Email' : 'Test Connection')}
                </button>
              </div>

              <button type="submit" className="btn-primary" disabled={saving || testing}>
                <LucideSave size={14} /> {saving ? 'Saving…' : 'Save SMTP Settings'}
              </button>
            </div>
          )}

          {metaInfo.last_tested_at && (
            <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
              Last tested: {new Date(metaInfo.last_tested_at).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' })}
              {metaInfo.updated_by_name ? ` · Last updated by ${metaInfo.updated_by_name}` : ''}
              {metaInfo.last_test_error ? ` · Error: ${metaInfo.last_test_error}` : ''}
            </div>
          )}
        </form>
      )}
    </div>
  );
};
