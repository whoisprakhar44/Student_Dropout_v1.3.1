export const CHAT_LAYERS = {
  CURATED: 'curated',
  SCHEMA: 'schema',
  SCHEMA_CITIZEN360: 'schema_citizen360',
  SCHEMA_PENSION: 'schema_pension',
  SCHEMA_SCHOOL: 'schema_school',
  SCHEMA_TRANSPORT: 'schema_transport',
  SCHEMA_ENERGY: 'schema_energy',
};

export const SCHEMA_DEPARTMENTS = [
  {
    id: 'school_education',
    alias: 'school',
    key: 'schema_school',
    layer: 'schema',
    name: 'School Education',
    shortName: 'School',
    description: 'Student attendance, demographics, marks, dropout risk (sims_schattd_mdf_schema)',
    badge: 'School Data',
    color: '#059669',
    database: 'sims_schattd_mdf_schema',
    available: true,
  },
  {
    id: 'higher_education',
    alias: 'higher_edu',
    key: 'schema_higher_education',
    layer: 'schema',
    name: 'Higher Education (APSCHE)',
    shortName: 'Higher Edu',
    description: 'Admissions, counseling allotments, candidate profiles & academic certificates (APSCHE, SBTET)',
    badge: 'Higher Edu Data',
    color: '#7c3aed',
    database: 'higher_education_mdf_schema',
    available: true,
  },
  {
    id: 'transport',
    key: 'schema_transport',
    layer: 'schema',
    name: 'Transport (Vahan)',
    shortName: 'Transport',
    description: 'Vehicle registrations, permits, chassis, RC status & tax defaulters (vahan_ap_mdf_schema)',
    badge: 'Transport Data',
    color: '#ea580c',
    database: 'vahan_ap_mdf_schema',
    available: true,
  },
  {
    id: 'energy',
    key: 'schema_energy',
    layer: 'schema',
    name: 'Energy & Power',
    shortName: 'Energy',
    description: 'Electricity billing, meters, tariffs & distribution (APCPDCL, APSPDCL, TRANSCO, GENCO)',
    badge: 'Energy Data',
    color: '#d97706',
    database: 'energy_mdf_schema',
    available: true,
  },
  {
    id: 'civil_supplies_pdsrcms',
    key: 'schema_civil_supplies',
    layer: 'schema',
    name: 'Civil Supplies & PDS',
    shortName: 'Civil Supplies',
    description: 'Ration cards, FPS shops, commodity allocations & rice cards (cs_public_mdf_schema)',
    badge: 'PDS & Ration',
    color: '#2563eb',
    database: 'cs_public_mdf_schema',
    available: true,
  },
  {
    id: 'gsws',
    key: 'schema_gsws',
    layer: 'schema',
    name: 'Grama / Ward Sachivalayam',
    shortName: 'GSWS',
    description: 'Village & ward secretariat staff, volunteer mapping & delivery (gswsonline_mdf_schema)',
    badge: 'GSWS Data',
    color: '#4f46e5',
    database: 'gswsonline_mdf_schema',
    available: true,
  },
  {
    id: 'public_health',
    key: 'schema_public_health',
    layer: 'schema',
    name: 'Public Health & CRS',
    shortName: 'Public Health',
    description: 'Civil registration system, birth & death records, PHC facilities (apsrdh_mdf_schema)',
    badge: 'CRS & Health',
    color: '#0891b2',
    database: 'apsrdh_mdf_schema',
    available: true,
  },
  {
    id: 'women_development_and_child_welfare',
    key: 'schema_wdcw',
    layer: 'schema',
    name: 'Women & Child Welfare (WDCW)',
    shortName: 'WDCW',
    description: 'Anganwadi centers, SNP nutrition, THR, maternal & child welfare (wdcw_mdf_schema)',
    badge: 'WDCW & Anganwadi',
    color: '#db2777',
    database: 'wdcw_mdf_schema',
    available: true,
  },
  {
    id: 'pension',
    key: 'schema_pension',
    layer: 'schema',
    name: 'NTR Pension',
    shortName: 'Pension',
    description: 'NTR Pension beneficiaries, monthly additions, unpaid records & transactions',
    badge: 'Pension Data',
    color: '#0284c7',
    database: 'pensionap_mdf_schema',
    available: true,
  }
];

export const DEFAULT_LAYER = CHAT_LAYERS.CURATED;
export const DEFAULT_DEPARTMENT = 'school_education';

export const STORAGE_KEYS = {
  SESSIONS: 'chatbot_widget_sessions',
  ACTIVE_SESSION_ID: 'chatbot_widget_active_session_id',
  ACTIVE_LAYER: 'chatbot_widget_active_layer',
  ACTIVE_DEPARTMENT: 'chatbot_widget_active_department',
  SDUI_SCHEMA_ENABLED: 'chatbot_sdui_schema_enabled',
  SDUI_PRIVILEGES: 'chatbot_sdui_privileges',
  VIEW_MODE: 'chatbot_widget_view_mode', // 'closed' | 'mini' | 'fullscreen'
  UNREAD_COUNT: 'chatbot_widget_unread_count',
  SUGGESTIONS_CACHE: 'chatbot_suggestions_cache',
  SUGGESTIONS_UPDATED_AT: 'chatbot_suggestions_updated_at',
  SUGGESTIONS_DISABLED: 'chatbot_suggestions_disabled',
  SUGGESTION_LAYOUT: 'chatbot_suggestion_layout',
  SCHEMA_CACHE: 'chatbot_canonical_schema_cache',
  SCHEMA_VERSION: 'chatbot_canonical_schema_version',
  SCHEMA_UPDATED_AT: 'chatbot_canonical_schema_updated_at',
  TTS_AUTO_PLAY: 'chatbot_tts_auto_play',
  TTS_RATE: 'chatbot_tts_rate',
  TTS_VOICE: 'chatbot_tts_voice',
  USER_INFO: 'userInfo',
  AUTH_TOKEN: 'token',
};

export const DEFAULT_SDUI_PRIVILEGES = {
  allowTableExport: false,
  allowCsvExport: false,
  allowExcelExport: false,
  allowCopyTable: false,
  copyProtection: true,
  devToolsProtection: false,
  canAccessChatbot: true,
  allowChatbotAccess: true,
  isSchemaEnabled: true,
  showAboutSection: true,
  role: 'Citizen Viewer',
  is_active: true,
  universal_overrides: {},
};

/**
 * Determine if DevTools inspection is restricted for the given SDUI privileges.
 * Returns false if the user is explicitly allowed to use dev tools or has an admin/analyst role.
 */
export const isDevToolsRestricted = (privileges) => {
  if (!privileges || typeof privileges !== 'object') return false;

  // 1. Explicit allow flags take precedence
  if (
    privileges.allowDevTools === true ||
    privileges.allow_devtools === true ||
    privileges.allowDevtools === true ||
    privileges.canAccessDevTools === true ||
    privileges.canUseDevTools === true
  ) {
    return false;
  }

  // 2. Explicit protection disabled flags (boolean false, 0, or string 'false'/'0')
  if (
    privileges.devToolsProtection === false ||
    privileges.devToolsProtection === 0 ||
    privileges.devToolsProtection === 'false' ||
    privileges.devToolsProtection === '0' ||
    privileges.devtools_protection === false ||
    privileges.devtools_protection === 0 ||
    privileges.devtools_protection === 'false' ||
    privileges.devtools_protection === '0'
  ) {
    return false;
  }

  // 3. User privilege overrides from RBAC
  if (
    privileges.user_overrides?.devtools_protection === false ||
    privileges.user_overrides?.devtools_protection === 0
  ) {
    return false;
  }

  // 4. Role-based bypass for administrative or analytics roles
  const role = String(privileges.role || '').toLowerCase();
  if (role === 'super admin' || role === 'data analyst' || role === 'admin') {
    return false;
  }

  // 5. Only restricted if explicitly set to true or 1
  return Boolean(
    privileges.devToolsProtection === true ||
    privileges.devToolsProtection === 1 ||
    privileges.devToolsProtection === 'true' ||
    privileges.devToolsProtection === '1' ||
    privileges.devtools_protection === true ||
    privileges.devtools_protection === 1 ||
    privileges.devtools_protection === 'true' ||
    privileges.devtools_protection === '1'
  );
};

export const SUGGESTION_LAYOUTS = {
  HORIZONTAL: 'horizontal',
  VERTICAL: 'vertical',
};

export const SUGGESTION_DEFAULTS = {
  LAYOUT: 'horizontal',
  DEBOUNCE_MS: 2000,
  MIN_CHARS: 3,
  MAX_ITEMS: 5,
  PREFIX_WEIGHT: 3.0,
  SUBSTRING_WEIGHT: 1.5,
  TOKEN_WEIGHT: 1.0,
  SEMANTIC_WEIGHT: 0.8,
};

export const VIEW_MODES = {
  CLOSED: 'closed',
  MINI: 'mini',
  FULLSCREEN: 'fullscreen',
};

export const ROLES = {
  USER: 'user',
  ASSISTANT: 'assistant',
};

export const TRANSPORT_MODES = {
  AUTO: 'auto',
  WEBSOCKET: 'websocket',
  HTTP: 'http',
};

export const WS_CONNECTION_STATUS = {
  DISCONNECTED: 'disconnected',
  CONNECTING: 'connecting',
  CONNECTED: 'connected',
  ERROR: 'error',
  FALLBACK_HTTP: 'fallback_http',
};

export const PLANNER_STEPS = {
  QUEUED: 'queued',
  WORKER_ASSIGNED: 'worker_assigned',
  GUARDRAIL_CHECK: 'guardrail_check',
  GENERATING_SQL: 'generating_sql',
  FORMATTING: 'formatting',
  COMPLETED: 'completed',
  CANCELLED: 'cancelled',
  BLOCKED: 'guardrail_blocked',
  FAILED: 'failed',
};

export const DEFAULT_BOT_INFO = {
  name: 'AP Citizen 360 AI Assistant',
  status: 'Online',
  subtitle: 'Always here to help you navigate',
};

export const INITIAL_WELCOME_MESSAGE = {
  id: 'msg_welcome_initial',
  role: ROLES.ASSISTANT,
  content: 'Hello! 👋 Welcome to AP Citizen 360 AI Assistant.\nPlease ask your question regarding the Citizen 360 database or policy documents in short.',
  timestamp: new Date().toISOString(),
};

export const INITIAL_SCHEMA_WELCOME_MESSAGE = {
  id: 'msg_welcome_schema_initial',
  role: ROLES.ASSISTANT,
  content: 'Hello! 🔍 Welcome to Schema Chat Mode.\nAsk questions directly about database tables, canonical columns, relational schemas, foreign keys, or underlying entity structures.',
  timestamp: new Date().toISOString(),
};

export const WELCOME_FAQ_QUESTIONS = [
  'How many male and female citizens are in the BC category?',
  'Find the number of citizens residing in each district.',
  'Calculate the total disbursed amount to SC category across all schemes.',
  'What are the top 5 event types in the event details table?',
  'What is the total annual benefit for active scheme enrollments?',
  'Show welfare disbursements grouped by department.',
  'How many beneficiaries are currently enrolled in education schemes?'
];

export const INITIAL_PENSION_SCHEMA_WELCOME_MESSAGE = {
  id: 'msg_welcome_pension_schema_initial',
  role: ROLES.ASSISTANT,
  content: 'Hello! 🔍 Welcome to NTR Pension Schema Mode.\nAsk questions directly about NTR Pension tables (`MONTHLY_ADDITIONS`, `UNPAID_PENSIONERS_DETAILS`, `MONTHLY_DELETIONS`, `SSP_REALTIME_TRANSACTIONS`, `PAYORDER_INFO_GSWS`), pensioner counts, disbursements, or district breakdowns.',
  timestamp: new Date().toISOString(),
};

export const WELCOME_PENSION_SCHEMA_FAQ_QUESTIONS = [
  'How many pensioners were added in each district?',
  'Count the newly added pensioners grouped by gender.',
  'What is the total monthly amount for new pensioners in Chittoor district?',
  'Show the top 5 mandals with highest added pensioners.',
  'Count unpaid pensioners grouped by scheme type in each district.'
];

export const INITIAL_SCHOOL_SCHEMA_WELCOME_MESSAGE = {
  id: 'msg_welcome_school_schema_initial',
  role: ROLES.ASSISTANT,
  content: 'Hello! 🎓 Welcome to School Education Schema Mode.\nAsk questions directly against the School Education MDF tables (`student_registry_ap`, `ap_uid_present_otherstates`) covering state student enrollment, UDISE schools, APAAR ID, academic streams, attendance, and interstate student tracking.',
  timestamp: new Date().toISOString(),
};

export const WELCOME_SCHOOL_SCHEMA_FAQ_QUESTIONS = [
  'Count enrolled students in student_registry_ap grouped by class_id.',
  'How many students are enrolled in each academic stream (0 vs 1)?',
  'Show count of students present in other states grouped by state_code.',
  'Find count of out-of-school children (oosc_yn = 1) in student_registry_ap.',
  'What is the distribution of students by gender in student_registry_ap?'
];

export const INITIAL_TRANSPORT_SCHEMA_WELCOME_MESSAGE = {
  id: 'msg_welcome_transport_schema_initial',
  role: ROLES.ASSISTANT,
  content: 'Hello! 🚗 Welcome to Transport Schema Mode.\nAsk questions directly against Transport MDF tables (`vt_owner`, `vh_permit`, `vt_fitness`, `vt_tax_defaulter_n`, etc.) covering vehicle registrations, permits, fitness certificates, and road tax.',
  timestamp: new Date().toISOString(),
};

export const WELCOME_TRANSPORT_SCHEMA_FAQ_QUESTIONS = [
  'Count registered vehicles in vt_owner grouped by vch_catg.',
  'Find total tax defaulters in vt_tax_defaulter_n grouped by off_cd.',
  'Show count of active permits in vh_permit grouped by pmt_type.',
  'How many vehicles have valid fitness certificates in vt_fitness?',
  'List vehicle owners with temporary registration in vt_owner_temp.'
];

export const WELCOME_SCHEMA_FAQ_QUESTIONS = [
  'List all available tables and their primary entities in the database.',
  'What are the foreign key relationships for citizen disbursement tables?',
  'Describe the columns and data types in the scheme_master table.',
  'Show table dependencies and join keys for welfare schemes.',
  'What is the indexing and partitioning structure for citizen event logs?'
];

export const INITIAL_ENERGY_SCHEMA_WELCOME_MESSAGE = {
  id: 'msg_welcome_energy_schema_initial',
  role: ROLES.ASSISTANT,
  content: 'Hello! ⚡ Welcome to Energy Schema Mode.\nAsk questions directly against the Energy MDF tables (APCPDCL, APSPDCL, APTRANSCO, APGENCO, NREDCAP) covering electricity billing, consumer connections, power distribution, tariff, and meter data.',
  timestamp: new Date().toISOString(),
};

export const WELCOME_ENERGY_SCHEMA_FAQ_QUESTIONS = [
  'Show total active consumer connections in APCPDCL.',
  'Find consumers with unpaid electricity bills over 3 months.',
  'Count LT billing records by tariff category.',
  'Show meter reading records for high-consumption consumers.',
  'List substations grouped by district in AP TRANSCO.',
];

export const INITIAL_HIGHER_EDUCATION_SCHEMA_WELCOME_MESSAGE = {
  id: 'msg_welcome_higher_education_schema_initial',
  role: ROLES.ASSISTANT,
  content: 'Hello! 🎓 Welcome to Higher Education Schema Mode.\nAsk questions directly against Higher Education MDF tables (APSCHE, SBTET, APPECET, ECET, ICET, PGECET, Polytechnic, CCIC, TWSH, Diploma) covering candidate counseling, admissions, allotments, academic certificates, and college seats.',
  timestamp: new Date().toISOString(),
};

export const WELCOME_HIGHER_EDUCATION_SCHEMA_FAQ_QUESTIONS = [
  'Count allotted candidates grouped by institute code in allotment.',
  'Show total candidate admissions in bipc_admissionsreporting.',
  'Find vacancy seats across colleges in catb_vacancy.',
  'What is the distribution of candidates by caste category in candidate?',
  'List diploma examination results grouped by grade in TBL_DIPLOMA_INTERNET_RESULT.'
];


