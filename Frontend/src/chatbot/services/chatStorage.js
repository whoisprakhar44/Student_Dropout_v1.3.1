import { STORAGE_KEYS, VIEW_MODES, CHAT_LAYERS, DEFAULT_LAYER, DEFAULT_DEPARTMENT, SCHEMA_DEPARTMENTS } from '../constants/chatbotConstants';
import {
  getAuthToken as getUniversalAuthToken,
  getCmfsId as getUniversalCmfsId,
  getUserName as getUniversalUserName,
  getEffectiveUsername as getUniversalEffectiveUsername,
  getTokenPayload as getUniversalTokenPayload,
  parseJwtPayload as parseUniversalJwtPayload,
} from './apiClient';

/**
 * Storage Service for persisting chatbot state in localStorage.
 * Includes graceful fallbacks in case localStorage is unavailable or corrupted.
 */

export const chatStorage = {
  /**
   * Load saved chat sessions
   */
  getSessions: () => {
    try {
      const data = localStorage.getItem(STORAGE_KEYS.SESSIONS);
      return data ? JSON.parse(data) : [];
    } catch (error) {
      console.warn('Failed to load chat sessions from localStorage:', error);
      return [];
    }
  },

  /**
   * Save chat sessions array
   */
  saveSessions: (sessions) => {
    try {
      localStorage.setItem(STORAGE_KEYS.SESSIONS, JSON.stringify(sessions));
    } catch (error) {
      console.warn('Failed to save chat sessions to localStorage:', error);
    }
  },

  /**
   * Get active layer ('curated' | 'schema')
   */
  getActiveLayer: () => {
    try {
      const layer = localStorage.getItem(STORAGE_KEYS.ACTIVE_LAYER);
      if (layer && Object.values(CHAT_LAYERS).includes(layer)) {
        return layer;
      }
      return DEFAULT_LAYER;
    } catch (error) {
      return DEFAULT_LAYER;
    }
  },

  /**
   * Save active layer
   */
  saveActiveLayer: (layer) => {
    try {
      if (layer) {
        localStorage.setItem(STORAGE_KEYS.ACTIVE_LAYER, layer);
      }
    } catch (error) {
      console.warn('Failed to save active layer to localStorage:', error);
    }
  },

  /**
   * Get active schema department ('pension' | 'transport' | 'civil_supplies_pdsrcms' | 'gsws')
   */
  getActiveDepartment: () => {
    try {
      const dept = localStorage.getItem(STORAGE_KEYS.ACTIVE_DEPARTMENT);
      if (dept) {
        const validIds = new Set(SCHEMA_DEPARTMENTS.map(d => d.id));
        const filtered = String(dept).split(',').map(s => s.trim()).filter(s => validIds.has(s));
        if (filtered.length > 0) return filtered.join(',');
      }
      return DEFAULT_DEPARTMENT;
    } catch (error) {
      return DEFAULT_DEPARTMENT;
    }
  },

  /**
   * Save active department
   */
  saveActiveDepartment: (dept) => {
    try {
      if (dept) {
        localStorage.setItem(STORAGE_KEYS.ACTIVE_DEPARTMENT, dept);
      }
    } catch (error) {
      console.warn('Failed to save active department to localStorage:', error);
    }
  },

  /**
   * Check if schema layer is enabled via SDUI / permissions / flag
   */
  getIsSchemaEnabled: () => {
    try {
      const stored = localStorage.getItem(STORAGE_KEYS.SDUI_SCHEMA_ENABLED);
      if (stored !== null) {
        return stored === 'true';
      }
      // Check env variable fallback or default to true
      const envVal = import.meta.env?.VITE_SCHEMA_CHAT_ENABLED;
      if (envVal !== undefined) {
        return envVal === 'true' || envVal === '1';
      }
      return true;
    } catch (error) {
      return true;
    }
  },

  /**
   * Save schema enabled status (SDUI backend control override)
   */
  saveIsSchemaEnabled: (enabled) => {
    try {
      localStorage.setItem(STORAGE_KEYS.SDUI_SCHEMA_ENABLED, String(Boolean(enabled)));
    } catch (error) {
      console.warn('Failed to save schema enabled status:', error);
    }
  },

  /**
   * Get SDUI user privileges (table export, copy permissions, copy protection, devtools protection)
   */
  getSduiPrivileges: () => {
    // Fallback to environment variables or defaults
    const parseEnvBool = (val, fallback) => {
      if (val === undefined || val === null || val === '') return fallback;
      return val === 'true' || val === '1';
    };

    try {
      const stored = localStorage.getItem(STORAGE_KEYS.SDUI_PRIVILEGES);
      if (stored) {
        const parsed = JSON.parse(stored);
        if (parsed && typeof parsed === 'object') {
          return {
            canAccessChatbot: parseEnvBool(import.meta.env?.VITE_ALLOW_CHATBOT_ACCESS, true),
            allowChatbotAccess: parseEnvBool(import.meta.env?.VITE_ALLOW_CHATBOT_ACCESS, true),
            ...parsed,
          };
        }
      }
    } catch (e) {
      console.warn('Failed to parse SDUI privileges from storage:', e);
    }

    return {
      allowTableExport: parseEnvBool(import.meta.env?.VITE_ALLOW_TABLE_EXPORT, false),
      allowCsvExport: parseEnvBool(import.meta.env?.VITE_ALLOW_CSV_EXPORT, false),
      allowExcelExport: parseEnvBool(import.meta.env?.VITE_ALLOW_EXCEL_EXPORT, false),
      allowCopyTable: parseEnvBool(import.meta.env?.VITE_ALLOW_COPY_TABLE, false),
      copyProtection: parseEnvBool(import.meta.env?.VITE_COPY_PROTECTION_ENABLED, true),
      devToolsProtection: parseEnvBool(import.meta.env?.VITE_DEVTOOLS_PROTECTION_ENABLED, false),
      canAccessChatbot: parseEnvBool(import.meta.env?.VITE_ALLOW_CHATBOT_ACCESS, true),
      allowChatbotAccess: parseEnvBool(import.meta.env?.VITE_ALLOW_CHATBOT_ACCESS, true),
      isSchemaEnabled: parseEnvBool(import.meta.env?.VITE_SCHEMA_CHAT_ENABLED, true),
      showAboutSection: parseEnvBool(import.meta.env?.VITE_SHOW_ABOUT_SECTION, true),
      role: 'Citizen Viewer',
      is_active: true,
      universal_overrides: {},
    };
  },

  /**
   * Save SDUI privileges
   */
  saveSduiPrivileges: (privileges) => {
    try {
      if (privileges && typeof privileges === 'object') {
        localStorage.setItem(STORAGE_KEYS.SDUI_PRIVILEGES, JSON.stringify(privileges));
      }
    } catch (e) {
      console.warn('Failed to save SDUI privileges:', e);
    }
  },

  /**
   * Get active session ID
   */
  getActiveSessionId: (layer = null) => {
    try {
      if (layer) {
        const key = `${STORAGE_KEYS.ACTIVE_SESSION_ID}_${layer}`;
        const val = localStorage.getItem(key);
        if (val) return val;
      }
      return localStorage.getItem(STORAGE_KEYS.ACTIVE_SESSION_ID) || null;
    } catch (error) {
      console.warn('Failed to get active session ID:', error);
      return null;
    }
  },

  /**
   * Save active session ID
   */
  saveActiveSessionId: (sessionId, layer = null) => {
    try {
      if (sessionId) {
        localStorage.setItem(STORAGE_KEYS.ACTIVE_SESSION_ID, sessionId);
        if (layer) {
          localStorage.setItem(`${STORAGE_KEYS.ACTIVE_SESSION_ID}_${layer}`, sessionId);
        }
      } else {
        localStorage.removeItem(STORAGE_KEYS.ACTIVE_SESSION_ID);
        if (layer) {
          localStorage.removeItem(`${STORAGE_KEYS.ACTIVE_SESSION_ID}_${layer}`);
        }
      }
    } catch (error) {
      console.warn('Failed to save active session ID:', error);
    }
  },

  /**
   * Get UI view mode ('closed' | 'mini' | 'fullscreen')
   */
  getViewMode: () => {
    try {
      const mode = localStorage.getItem(STORAGE_KEYS.VIEW_MODE);
      return Object.values(VIEW_MODES).includes(mode) ? mode : VIEW_MODES.CLOSED;
    } catch (error) {
      return VIEW_MODES.CLOSED;
    }
  },

  /**
   * Save UI view mode
   */
  saveViewMode: (mode) => {
    try {
      localStorage.setItem(STORAGE_KEYS.VIEW_MODE, mode);
    } catch (error) {
      console.warn('Failed to save view mode:', error);
    }
  },

  /**
   * Get unread badge count
   */
  getUnreadCount: () => {
    try {
      const val = localStorage.getItem(STORAGE_KEYS.UNREAD_COUNT);
      return val ? parseInt(val, 10) : 0;
    } catch (error) {
      return 0;
    }
  },

  /**
   * Save unread count
   */
  saveUnreadCount: (count) => {
    try {
      localStorage.setItem(STORAGE_KEYS.UNREAD_COUNT, count.toString());
    } catch (error) {
      console.warn('Failed to save unread count:', error);
    }
  },

  /**
   * Get suggestion layout ('horizontal' | 'vertical')
   */
  getSuggestionLayout: () => {
    try {
      const layout = localStorage.getItem(STORAGE_KEYS.SUGGESTION_LAYOUT);
      if (layout === 'horizontal' || layout === 'vertical') {
        return layout;
      }
      return null;
    } catch (error) {
      return null;
    }
  },

  /**
   * Save suggestion layout preference
   */
  saveSuggestionLayout: (layout) => {
    try {
      if (layout) {
        localStorage.setItem(STORAGE_KEYS.SUGGESTION_LAYOUT, layout);
      }
    } catch (error) {
      console.warn('Failed to save suggestion layout preference:', error);
    }
  },

  /**
   * Parse and decode JSON Web Token (JWT) payload
   */
  parseJwtPayload: (token) => {
    return parseUniversalJwtPayload(token);
  },

  /**
   * Extract decoded JWT user claims from active token
   */
  getUserPayloadFromJwt: () => {
    return getUniversalTokenPayload();
  },

  /**
   * Extract unique username from token (strictly cfmsId or name, fallback 'user')
   */
  getStoredUsername: () => {
    return getUniversalCmfsId() || getUniversalUserName() || 'user';
  },

  /**
   * Alias for getStoredUsername to explicitly denote userId retrieval
   */
  getUserId: () => {
    return getUniversalCmfsId() || getUniversalUserName() || 'user';
  },

  /**
   * Extract user display name from JWT token (strictly 'name' e.g. "Kishore")
   */
  getUserDisplayName: () => {
    return getUniversalUserName() || getUniversalCmfsId() || 'User';
  },

  /**
   * Extract user role from JWT token
   */
  getUserRole: () => {
    try {
      const payload = getUniversalTokenPayload();
      if (payload) {
        if (payload.role) return String(payload.role).trim();
        if (payload.userRole) return String(payload.userRole).trim();
        if (Array.isArray(payload.posts) && payload.posts.length > 0 && payload.posts[0].postName) {
          return String(payload.posts[0].postName).trim();
        }
      }
    } catch {}
    return null;
  },

  /**
   * Extract user department from JWT token
   */
  getUserDepartment: () => {
    try {
      const payload = getUniversalTokenPayload();
      if (payload) {
        if (payload.department) return payload.department;
        if (payload.dept_id) return payload.dept_id;
        if (payload.deptId) return payload.deptId;
        if (payload.deptName) return payload.deptName;
        if (Array.isArray(payload.posts) && payload.posts.length > 0) {
          return payload.posts[0].deptName || payload.posts[0].deptId || null;
        }
      }
    } catch {}
    return null;
  },

  /**
   * Extract CFMS ID from JWT token (unique cfmsId)
   */
  getCfmsId: () => {
    return getUniversalCmfsId();
  },

  /**
   * Save active username into localStorage
   */
  setStoredUsername: (username) => {
    try {
      if (username && typeof username === 'string') {
        const val = username.trim();
        localStorage.setItem('username', val);
        localStorage.setItem('cfmsId', val);
        localStorage.setItem('cfms_id', val);
        localStorage.setItem('userId', val);
      }
    } catch (err) {
      console.warn('Failed to save username to localStorage:', err);
    }
  },

  /**
   * Save user display name into localStorage
   */
  setStoredDisplayName: (name) => {
    try {
      if (name && typeof name === 'string') {
        localStorage.setItem('name', name.trim());
        localStorage.setItem('displayName', name.trim());
      }
    } catch (err) {
      console.warn('Failed to save display name to localStorage:', err);
    }
  },

  /**
   * Extract authentication token from localStorage (strictly ssoAccessToken via apiClient)
   */
  getAuthToken: () => {
    return getUniversalAuthToken();
  },

  /**
   * Clear all chatbot storage data
   */
  clearAll: () => {
    try {
      Object.values(STORAGE_KEYS).forEach((key) => localStorage.removeItem(key));
    } catch (error) {
      console.warn('Failed to clear chatbot localStorage:', error);
    }
  },
};
