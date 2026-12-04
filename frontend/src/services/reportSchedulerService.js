import api from './api';

export const reportSchedulerService = {
  getRegistry: () => api.get('/report-scheduler/registry/'),
  getSchedules: (params) => api.get('/report-scheduler/schedules/', { params }),
  getSchedule: (id) => api.get(`/report-scheduler/schedules/${id}/`),
  createSchedule: (data) => api.post('/report-scheduler/schedules/', data),
  updateSchedule: (id, data) => api.put(`/report-scheduler/schedules/${id}/`, data),
  deleteSchedule: (id) => api.delete(`/report-scheduler/schedules/${id}/`),
  pauseSchedule: (id) => api.post(`/report-scheduler/schedules/${id}/pause/`),
  resumeSchedule: (id) => api.post(`/report-scheduler/schedules/${id}/resume/`),
  duplicateSchedule: (id) => api.post(`/report-scheduler/schedules/${id}/duplicate/`),
  sendNow: (id, sync = false) => api.post(`/report-scheduler/schedules/${id}/send-now/${sync ? '?sync=true' : ''}`, { sync }),
  sendTestEmail: (id, testEmail) => api.post(`/report-scheduler/schedules/${id}/send-test/`, { test_email: testEmail }),
  previewEmail: (payload) => api.post('/report-scheduler/schedules/preview/', payload),

  getDeliveryHistory: (params) => api.get('/report-scheduler/history/', { params }),
  getDeliveryDetail: (id) => api.get(`/report-scheduler/history/${id}/`),
  retryDelivery: (id) => api.post(`/report-scheduler/history/${id}/retry/`),
  downloadAttachment: (tokenOrId) =>
    api.get(`/report-scheduler/attachments/${encodeURIComponent(tokenOrId)}/download/`, {
      responseType: 'blob',
    }),
  getAuditLogs: (params) => api.get('/report-scheduler/audit-logs/', { params }),
  getSmtpConfig: () => api.get('/report-scheduler/smtp-config/'),
  saveSmtpConfig: (data) => api.put('/report-scheduler/smtp-config/', data),
  testSmtpConfig: (data) => api.post('/report-scheduler/smtp-config/test/', data),
};
