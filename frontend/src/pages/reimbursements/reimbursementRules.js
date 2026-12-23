export const REIMBURSEMENT_CATEGORY_TABS = [
  { slug: 'connectivity-charges', label: 'Connectivity Charges', code: 'CONNECTIVITY_CHARGES' },
  { slug: 'eb-connection-charges', label: 'EB Connection Charges', code: 'EB_CONNECTION_CHARGES' },
  { slug: 'energy-charges', label: 'Energy Charges', code: 'ENERGY_CHARGES' },
  { slug: 'qa-charges', label: 'QA Charges', code: 'QA_CHARGES' },
  { slug: 'rent', label: 'Rent', code: 'RENT' },
  { slug: 'row-charges', label: 'ROW Charges', code: 'ROW_CHARGES' },
];

export const GST_RATES = [0, 5, 12, 18, 28];

export const RING_OPTIONS = ['R1', 'R2', 'R3', 'R4', 'R5', 'R6', 'R7', 'R8'];

export const LEVEL_ORDER = ['CIRCLE', 'DISTRICT', 'BLOCK', 'GP'];

const CATEGORY_CODE_BY_KEY = {
  connectivitycharges: 'CONNECTIVITY_CHARGES',
  ebconnectioncharges: 'EB_CONNECTION_CHARGES',
  energycharges: 'ENERGY_CHARGES',
  qacharges: 'QA_CHARGES',
  rowcharges: 'ROW_CHARGES',
  rent: 'RENT',
};

const SUBCATEGORY_RULES = {
  CONNECTIVITY_SIP: { category: 'CONNECTIVITY_CHARGES', names: ['sip', 'sipcharges'] },
  CONNECTIVITY_ILL: { category: 'CONNECTIVITY_CHARGES', names: ['ill', 'illcharges', 'ill-charges'] },
  CONNECTIVITY_MPLS: { category: 'CONNECTIVITY_CHARGES', names: ['mpls'] },
  CONNECTIVITY_SMPP_WHATSAPP: { category: 'CONNECTIVITY_CHARGES', names: ['smpp/whatsapp', 'smppwhatsapp'] },
  EB_CONNECTION_SNOC: { category: 'EB_CONNECTION_CHARGES', names: ['snoc'] },
  EB_CONNECTION_GP: { category: 'EB_CONNECTION_CHARGES', names: ['gp'] },
  ENERGY_SNOC_EB: { category: 'ENERGY_CHARGES', names: ['snoceb'] },
  ENERGY_SNOC_DIESEL: { category: 'ENERGY_CHARGES', names: ['snocdiesel', 'snoc-deisel/def', 'snocdeiseldef'] },
  ENERGY_GP_EB: { category: 'ENERGY_CHARGES', names: ['gpeb'] },
  QA_CHARGES_DEFAULT: { category: 'QA_CHARGES', names: ['', 'qacharges'] },
  ROW_RESTORATION: { category: 'ROW_CHARGES', names: ['restorationcharges', 'restoration/reinstatementcharges'] },
  ROW_SUPERVISION: { category: 'ROW_CHARGES', names: ['supervisioncharges'] },
  ROW_BG: { category: 'ROW_CHARGES', names: ['bgcharges'] },
  ROW_INSURANCE: { category: 'ROW_CHARGES', names: ['insurancecharges'] },
  ROW_POLE_RENTAL: { category: 'ROW_CHARGES', names: ['polerentalcharges'] },
  RENT_SNOC: { category: 'RENT', names: ['snoc', 'snoc-rent', 'snocrent'] },
};

export const normalizeTextKey = (val) =>
  String(val || '')
    .trim()
    .replace(/\s+/g, '')
    .toLowerCase();

export const toCodeFallback = (str) =>
  String(str || '')
    .trim()
    .toUpperCase()
    .replace(/[^A-Z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '');

export const round2 = (n) => Math.round((Number(n || 0) + Number.EPSILON) * 100) / 100;

export const formatMoney = (val) => {
  const num = Number(val || 0);
  return `₹${num.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
};

export const resolveCategoryCode = (ref) => {
  const code = String(ref?.categoryCode || '').trim().toUpperCase();
  if (code && Object.values(CATEGORY_CODE_BY_KEY).includes(code)) return code;
  const key = normalizeTextKey(ref?.category);
  return CATEGORY_CODE_BY_KEY[key] || null;
};

export const resolveSubCategoryCode = (ref) => {
  const subCode = String(ref?.subCategoryCode || '').trim().toUpperCase();
  if (subCode && SUBCATEGORY_RULES[subCode]) return subCode;
  const catCode = resolveCategoryCode(ref);
  if (!catCode) return null;
  const subKey = normalizeTextKey(ref?.subCategory);
  for (const [ruleCode, cfg] of Object.entries(SUBCATEGORY_RULES)) {
    if (cfg.category === catCode && cfg.names.includes(subKey)) {
      return ruleCode;
    }
  }
  return null;
};

export const isQaChargesCategory = (ref) => resolveCategoryCode(ref) === 'QA_CHARGES';

export const shouldShowClaimPeriod = (ref) => {
  const cat = resolveCategoryCode(ref);
  return cat !== 'QA_CHARGES' && cat !== 'EB_CONNECTION_CHARGES';
};

export const shouldShowRing = (ref) => {
  const cat = resolveCategoryCode(ref);
  const sub = resolveSubCategoryCode(ref);
  return cat === 'ROW_CHARGES' || sub === 'EB_CONNECTION_GP';
};

export const shouldShowProductName = (ref) => resolveSubCategoryCode(ref) !== 'EB_CONNECTION_GP';

export const isPreApprovalRequired = (ref) => {
  const sub = resolveSubCategoryCode(ref);
  return sub === 'ROW_RESTORATION' || sub === 'ROW_SUPERVISION';
};

export const hasLocationLevel = (level, target) => {
  const curIdx = LEVEL_ORDER.indexOf(String(level || 'GP').toUpperCase());
  const targetIdx = LEVEL_ORDER.indexOf(String(target || '').toUpperCase());
  if (targetIdx < 0) return false;
  return (curIdx >= 0 ? curIdx : LEVEL_ORDER.length - 1) >= targetIdx;
};

export const computePackageNumber = (circleName, stateSettings = []) => {
  const cKey = normalizeTextKey(circleName);
  if (!cKey) return '';
  const activeStates = (Array.isArray(stateSettings) ? stateSettings : []).filter(
    (s) => s && s.active !== false,
  );
  const match = activeStates.find((s) => {
    const sName = normalizeTextKey(s.name || s.stateName || s.data?.stateName);
    const cName = normalizeTextKey(s.data?.circleName || s.circleName);
    return sName === cKey || cName === cKey;
  });
  return match?.data?.packageNumber || match?.packageNumber || '';
};
