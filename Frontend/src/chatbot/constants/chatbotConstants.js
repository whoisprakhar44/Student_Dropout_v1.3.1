export const CHAT_LAYERS = {
  CURATED: 'curated',
  SCHEMA: 'schema',
  SCHEMA_CITIZEN360: 'schema_citizen360',
  SCHEMA_PENSION: 'schema_pension',
  SCHEMA_TRANSPORT: 'schema_transport',
  SCHEMA_CIVIL_SUPPLIES: 'schema_civil_supplies',
  SCHEMA_GSWS: 'schema_gsws',
  SCHEMA_STUDENT_DROPOUT: 'schema_student_dropout',
};

export const SCHEMA_DEPARTMENTS = [
  {
    id: 'pension',
    key: 'schema_pension',
    layer: 'schema',
    name: 'NTR Pension',
    shortName: 'Pension',
    description: 'NTR Pension beneficiaries, monthly additions, unpaid records & transactions (pensionap_mdf_schema)',
    badge: 'Pension Data',
    color: '#0284c7',
    database: 'pensionap_mdf_schema',
    available: true,
  },
  {
    id: 'transport',
    key: 'schema_transport',
    layer: 'schema',
    name: 'Transport (VAHAN & APSRTC)',
    shortName: 'Transport',
    description: 'VAHAN vehicle registrations, PUCC, fitness & permits + APSRTC bus routes, depots & operations (apdl_models_curated)',
    badge: 'Transport Data',
    color: '#ea580c',
    database: 'apdl_models_curated',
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
    id: 'student_dropout_usecase',
    key: 'schema_student_dropout',
    layer: 'schema',
    name: 'Student Dropout Usecase',
    shortName: 'Dropout Usecase',
    description: 'Student dropout risk & usecase MDF tables (pending YAML schema upload)',
    badge: 'Dropout Usecase',
    color: '#059669',
    database: 'student_dropout_usecase_mdf_schema',
    available: true,
  },
];

export const DEFAULT_LAYER = CHAT_LAYERS.CURATED;
export const DEFAULT_DEPARTMENT = 'pension';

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

export const INITIAL_TRANSPORT_SCHEMA_WELCOME_MESSAGE = {
  id: 'msg_welcome_transport_schema_initial',
  role: ROLES.ASSISTANT,
  content: 'Hello! 🚌 Welcome to Transport (VAHAN & APSRTC) Schema Mode.\nAsk questions directly against `apdl_models_curated` transport tables (`vahan_all_details_tab`, `apsrtc_geography_organization_details`, `apsrtc_service_networking_tab`, `service_operations_tracking`) covering vehicle registrations, fuel/class mix, PUCC, fitness, permits, bus routes, depots, and operations.',
  timestamp: new Date().toISOString(),
};

export const WELCOME_TRANSPORT_SCHEMA_FAQ_QUESTIONS = [
  'Show the number of VAHAN registration records in each district.',
  'How many vehicle records are there for each fuel type?',
  'Show me the total number of APSRTC depots in each zone.',
  'Show the number of APSRTC bus services available under each service type.',
  'Show the top 10 APSRTC depots with the highest number of associated bus services.'
];

export const INITIAL_CIVIL_SUPPLIES_SCHEMA_WELCOME_MESSAGE = {
  id: 'msg_welcome_civil_supplies_schema_initial',
  role: ROLES.ASSISTANT,
  content: 'Hello! 🛒 Welcome to Civil Supplies & PDS Schema Mode.\nAsk questions directly against Civil Supplies MDF tables (`ration_card_master`, `fps`, `allocation`, `allocation_commodity`, etc.) covering ration cards, FPS shops, and commodity allocations.',
  timestamp: new Date().toISOString(),
};

export const WELCOME_CIVIL_SUPPLIES_SCHEMA_FAQ_QUESTIONS = [
  'Count ration cards grouped by card type.',
  'How many FPS shops are active in each district?',
  'Show monthly commodity allocations across districts.'
];

export const INITIAL_GSWS_SCHEMA_WELCOME_MESSAGE = {
  id: 'msg_welcome_gsws_schema_initial',
  role: ROLES.ASSISTANT,
  content: 'Hello! 🏛️ Welcome to Grama / Ward Sachivalayam (GSWS) Schema Mode.\nAsk questions directly against GSWS MDF tables covering secretariats, staff, volunteer mapping, and citizen service delivery.',
  timestamp: new Date().toISOString(),
};

export const WELCOME_GSWS_SCHEMA_FAQ_QUESTIONS = [
  'Count secretariats grouped by district.',
  'Show volunteer mapping counts across mandals.',
  'List active GSWS service delivery records.'
];

export const INITIAL_STUDENT_DROPOUT_SCHEMA_WELCOME_MESSAGE = {
  id: 'msg_welcome_student_dropout_schema_initial',
  role: ROLES.ASSISTANT,
  content: 'Hello! 🎓 Welcome to Student Dropout Usecase Schema Mode.\nAsk questions directly against the Student Dropout Usecase MDF tables once their YAML schemas are indexed.',
  timestamp: new Date().toISOString(),
};

export const WELCOME_STUDENT_DROPOUT_SCHEMA_FAQ_QUESTIONS = [
  'Show student dropout counts by district.',
  'List schools with high student dropout rates.',
  'Analyze dropout risk indicators across mandals.'
];

export const WELCOME_SCHEMA_FAQ_QUESTIONS = [
  'List all available tables and their primary entities in the database.',
  'What are the foreign key relationships for citizen disbursement tables?',
  'Describe the columns and data types in the scheme_master table.',
  'Show table dependencies and join keys for welfare schemes.',
  'What is the indexing and partitioning structure for citizen event logs?'
];


