import React, { useState } from 'react';
import {
  LucideKeyRound,
  LucideLogOut,
  LucideX,
} from 'lucide-react';
import { reimbursementService } from '../../services/reimbursementService';
import { useToast } from '../../context/ToastContext';

export const NetInfraSessionBar = ({ onSessionChange }) => {
  const { showToast } = useToast();
  const [sessionInfo, setSessionInfo] = useState(() => reimbursementService.getStoredSession());
  const [loginOpen, setLoginOpen] = useState(false);
  const [phoneNumber, setPhoneNumber] = useState('');
  const [password, setPassword] = useState('');
  const [loggingIn, setLoggingIn] = useState(false);

  const handleLogin = async (e) => {
    e.preventDefault();
    if (!phoneNumber.trim() || !password) {
      showToast('Phone number and password are required.', 'error');
      return;
    }
    setLoggingIn(true);
    try {
      await reimbursementService.loginNetInfra({ phoneNumber: phoneNumber.trim(), password });
      const next = reimbursementService.getStoredSession();
      setSessionInfo(next);
      setLoginOpen(false);
      setPassword('');
      showToast('Connected NetInfra billing account.', 'success');
      if (onSessionChange) onSessionChange();
    } catch (err) {
      showToast(err?.message || 'NetInfra login failed.', 'error');
    } finally {
      setLoggingIn(false);
    }
  };

  const handleClear = () => {
    reimbursementService.clearNetInfraSession();
    setSessionInfo(reimbursementService.getStoredSession());
    showToast('Switched back to enterprise-managed NetInfra connection.', 'info');
    if (onSessionChange) onSessionChange();
  };

  return (
    <>
      <div
        className="card"
        style={{
          padding: '0.55rem 0.9rem',
          marginBottom: '1rem',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: '0.75rem',
        }}
      >
        <div style={{ fontSize: '0.82rem', fontWeight: 600, color: 'var(--text-muted)' }}>
          NetInfra Billing Service
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
          <span
            style={{
              fontSize: '0.76rem',
              padding: '0.25rem 0.6rem',
              borderRadius: '999px',
              background: sessionInfo.hasUserToken ? '#ecfdf5' : '#eff6ff',
              color: sessionInfo.hasUserToken ? '#047857' : '#1d4ed8',
              border: `1px solid ${sessionInfo.hasUserToken ? '#a7f3d0' : '#bfdbfe'}`,
              fontWeight: 600,
            }}
          >
            {sessionInfo.hasUserToken
              ? `NetInfra User: ${sessionInfo.user?.phoneNumber || 'Connected'}`
              : 'NetInfra: Enterprise Session'}
          </span>

          <button
            type="button"
            className="btn-secondary"
            style={{ fontSize: '0.78rem', padding: '0.35rem 0.7rem', display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}
            onClick={() => setLoginOpen(true)}
            title="Switch to a specific NetInfra user token for maker/checker approvals"
          >
            <LucideKeyRound size={14} />
            {sessionInfo.hasUserToken ? 'Switch User' : 'User Login'}
          </button>

          {sessionInfo.hasUserToken && (
            <button
              type="button"
              className="btn-secondary"
              style={{ fontSize: '0.78rem', padding: '0.35rem 0.65rem', display: 'inline-flex', alignItems: 'center', gap: '0.3rem' }}
              onClick={handleClear}
              title="Revert to HERO default NetInfra token"
            >
              <LucideLogOut size={14} />
              Reset
            </button>
          )}
        </div>
      </div>

      {loginOpen && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(15, 23, 42, 0.55)',
            zIndex: 1000,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            padding: '1rem',
          }}
        >
          <div className="card" style={{ width: '100%', maxWidth: '420px', padding: '1.25rem' }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '0.75rem' }}>
              <h3 style={{ margin: 0, fontSize: '1.05rem', fontWeight: 700 }}>NetInfra Account Sign-In</h3>
              <button type="button" className="btn-secondary" onClick={() => setLoginOpen(false)} style={{ padding: '4px' }}>
                <LucideX size={16} />
              </button>
            </div>
            <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)', marginTop: 0 }}>
              Optional: sign in with a specific NetInfra user&apos;s phone number and password (`POST /api/auth/login`) to act under that user&apos;s claim/approval scope.
            </p>
            <form onSubmit={handleLogin} style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
              <div>
                <label className="form-label">Phone Number</label>
                <input
                  type="text"
                  className="form-input"
                  value={phoneNumber}
                  onChange={(e) => setPhoneNumber(e.target.value)}
                  placeholder="e.g. 9654673404"
                  required
                />
              </div>
              <div>
                <label className="form-label">Password</label>
                <input
                  type="password"
                  className="form-input"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="NetInfra password"
                  required
                />
              </div>
              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.5rem', marginTop: '0.5rem' }}>
                <button type="button" className="btn-secondary" onClick={() => setLoginOpen(false)}>
                  Cancel
                </button>
                <button type="submit" className="btn-primary" disabled={loggingIn}>
                  {loggingIn ? 'Signing in...' : 'Connect Account'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </>
  );
};
