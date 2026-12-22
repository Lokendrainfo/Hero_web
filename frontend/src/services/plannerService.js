import api from './api';

export const plannerService = {
  /**
   * Discovers available BOQ plans from NetInfra BOQ Planner API.
   * GET /api/v1/planner/boq/plans/
   */
  getAllPlans: async (params = {}) => {
    const res = await api.get('/planner/boq/plans/', { params });
    return res?.data?.data || res?.data || res;
  },

  getAllBoqPlans: async (params = {}) => {
    const res = await api.get('/planner/boq/plans/', { params });
    return res?.data?.data || res?.data || res;
  },

  /**
   * Fetches BOQ plan details by BOQ ID from backend NetInfra BOQ Planner proxy endpoint.
   * GET /api/v1/planner/boq/{boqId}/
   */
  getPlanDetails: async (planId) => {
    const cleanId = String(planId).trim();
    const res = await api.get(`/planner/boq/${cleanId}/`);
    return res?.data?.data || res?.data || res;
  },

  getBoqPlanDetails: async (boqId) => {
    const cleanId = String(boqId).trim();
    const res = await api.get(`/planner/boq/${cleanId}/`);
    return res?.data?.data || res?.data || res;
  },

  /**
   * Fetches BOQ map layers (GeoJSON paths & nodes extracted from NetInfra BOQ KMZ) by BOQ ID.
   * GET /api/v1/planner/boq/{boqId}/map-layers/
   */
  getPlanMapLayers: async (planId) => {
    const cleanId = String(planId).trim();
    const res = await api.get(`/planner/boq/${cleanId}/map-layers/`);
    return res?.data?.data || res?.data || res;
  },

  getBoqPlanMapLayers: async (boqId) => {
    const cleanId = String(boqId).trim();
    const res = await api.get(`/planner/boq/${cleanId}/map-layers/`);
    return res?.data?.data || res?.data || res;
  },

  /**
   * Fetches BOQ map layers for multiple plans concurrently.
   * POST /api/v1/planner/boq/multi-map-layers/
   */
  getMultiPlanMapLayers: async (planIds) => {
    const cleanIds = (planIds || []).map(p => String(p).trim()).filter(Boolean);
    const res = await api.post('/planner/boq/multi-map-layers/', { plan_ids: cleanIds });
    return res?.data?.data || res?.data || res;
  }
};
