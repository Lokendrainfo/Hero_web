import api from './api';

export const reportService = {
  getMachineReport: (params) => api.get('/reports/machines/', { params }),
  getFuelReport: (params) => api.get('/reports/fuel/', { params }),
  getExpenseReport: (params) => api.get('/reports/expenses/', { params }),
  getHddShotReport: (params) => api.get('/reports/hdd-shots/', { params }),
  exportHddShotReportExcel: (params) => api.get('/reports/hdd-shots/', {
    params: { ...params, export: 'excel' },
    responseType: 'blob'
  }),
  getBlowingReport: (params) => api.get('/reports/blowing/', { params }),
  exportBlowingReportExcel: (params) => api.get('/reports/blowing/', {
    params: { ...params, export: 'excel' },
    responseType: 'blob'
  })
};
