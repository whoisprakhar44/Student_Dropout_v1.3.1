export const CHAT_LAYERS = {
  CURATED: 'curated',
  SCHEMA: 'schema',
  SCHEMA_CITIZEN360: 'schema_citizen360',
  SCHEMA_PENSION: 'schema_pension',
};

export const SCHEMA_DEPARTMENTS = [
  {
    id: 'pension',
    key: 'schema_pension',
    layer: 'schema',
    name: 'Pension',
    shortName: 'Pension',
    description: 'NTR Pension beneficiaries, monthly additions, unpaid records & transactions',
    badge: 'Pension Data',
    color: '#0284c7',
    available: true,
  },
  {
    id: 'ap_citizen360',
    key: 'schema_citizen360',
    layer: 'schema',
    name: 'AP Citizen 360',
    shortName: 'Citizen 360',
    description: 'AP Citizen 360 schema models, demographics, land & welfare schemes',
    badge: 'Citizen Data',
    color: '#7c3aed',
    available: true,
  }
];

export const DEFAULT_LAYER = CHAT_LAYERS.CURATED;
export const DEFAULT_DEPARTMENT = 'ap_citizen360';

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
  devToolsProtection: true,
  canAccessChatbot: true,
  allowChatbotAccess: true,
  isSchemaEnabled: true,
  showAboutSection: true,
  role: 'Citizen Viewer',
  is_active: true,
  universal_overrides: {},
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

export const WELCOME_SCHEMA_FAQ_QUESTIONS = [
  'List all available tables and their primary entities in the database.',
  'What are the foreign key relationships for citizen disbursement tables?',
  'Describe the columns and data types in the scheme_master table.',
  'Show table dependencies and join keys for welfare schemes.',
  'What is the indexing and partitioning structure for citizen event logs?'
];


