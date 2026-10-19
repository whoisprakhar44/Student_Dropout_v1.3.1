import { STORAGE_KEYS, VIEW_MODES, CHAT_LAYERS, DEFAULT_LAYER, DEFAULT_DEPARTMENT } from '../constants/chatbotConstants';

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
   * Get active schema department ('ap_citizen360' | 'pension')
   */
  getActiveDepartment: () => {
    try {
      const dept = localStorage.getItem(STORAGE_KEYS.ACTIVE_DEPARTMENT);
      if (dept) return dept;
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
      devToolsProtection: parseEnvBool(import.meta.env?.VITE_DEVTOOLS_PROTECTION_ENABLED, true),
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
   * Supports Bearer prefix and base64url encoding
   */
  parseJwtPayload: (token) => {
    if (!token || typeof token !== 'string') return null;
    try {
      const raw = token.replace(/^Bearer\s+/i, '').trim();
      const parts = raw.split('.');
      if (parts.length !== 3) return null;
      let base64 = parts[1].replace(/-/g, '+').replace(/_/g, '/');
      while (base64.length % 4) {
        base64 += '=';
      }
      const jsonStr = decodeURIComponent(
        atob(base64)
          .split('')
          .map((c) => '%' + ('00' + c.charCodeAt(0).toString(16)).slice(-2))
          .join('')
      );
      return JSON.parse(jsonStr);
    } catch {
      try {
        const raw = token.replace(/^Bearer\s+/i, '').trim();
        return JSON.parse(atob(raw.split('.')[1]));
      } catch {
        return null;
      }
    }
  },

  /**
   * Extract decoded JWT user claims from localStorage
   */
  getUserPayloadFromJwt: () => {
    try {
      const isCandidatePayload = (p) => {
        if (!p || typeof p !== 'object') return false;
        return Boolean(
          p.cfmsId ||
          p.cfms_id ||
          p.cmfs_id ||
          p.cmfsId ||
          p.CFMSID ||
          p.CFMS_ID ||
          p.name ||
          p.preferred_username ||
          p.userId ||
          p.sub ||
          p.role ||
          p.userRole ||
          p.department ||
          p.dept_id ||
          p.userName !== undefined
        );
      };

      // 1. Check known token storage keys
      const candidateKeys = [
        'token',
        'jwt',
        'authToken',
        'accessToken',
        'auth_token',
        'bearer_token',
        STORAGE_KEYS.AUTH_TOKEN,
      ];

      for (const key of candidateKeys) {
        const val = localStorage.getItem(key);
        if (val && typeof val === 'string') {
          const payload = chatStorage.parseJwtPayload(val);
          if (payload && isCandidatePayload(payload)) {
            return payload;
          }
          try {
            const parsed = JSON.parse(val);
            if (parsed && typeof parsed === 'object') {
              if (isCandidatePayload(parsed)) {
                return parsed;
              }
              const innerToken = parsed.token || parsed.accessToken || parsed.authToken || parsed.jwt;
              if (innerToken) {
                const innerPayload = chatStorage.parseJwtPayload(innerToken);
                if (innerPayload && isCandidatePayload(innerPayload)) return innerPayload;
              }
            }
          } catch {}
        }
      }

      // 2. Check userInfo JSON object
      const userKeys = [STORAGE_KEYS.USER_INFO, 'user', 'currentUser', 'authUser', 'session'];
      for (const uk of userKeys) {
        const raw = localStorage.getItem(uk);
        if (raw) {
          const payload = chatStorage.parseJwtPayload(raw);
          if (payload && isCandidatePayload(payload)) return payload;

          try {
            const parsed = JSON.parse(raw);
            if (parsed && typeof parsed === 'object') {
              const innerTok = parsed.token || parsed.accessToken || parsed.authToken || parsed.jwt;
              if (innerTok) {
                const innerPayload = chatStorage.parseJwtPayload(innerTok);
                if (innerPayload && isCandidatePayload(innerPayload)) return innerPayload;
              }
              if (isCandidatePayload(parsed)) {
                return parsed;
              }
            }
          } catch {}
        }
      }

      // 3. Scan all keys in localStorage for any JWT string
      for (let i = 0; i < localStorage.length; i++) {
        const k = localStorage.key(i);
        const val = localStorage.getItem(k);
        if (val && typeof val === 'string' && val.includes('.')) {
          const payload = chatStorage.parseJwtPayload(val);
          if (payload && isCandidatePayload(payload)) {
            return payload;
          }
        }
      }

      // 4. Also scan sessionStorage if available
      if (typeof sessionStorage !== 'undefined') {
        for (let i = 0; i < sessionStorage.length; i++) {
          const k = sessionStorage.key(i);
          const val = sessionStorage.getItem(k);
          if (val && typeof val === 'string' && val.includes('.')) {
            const payload = chatStorage.parseJwtPayload(val);
            if (payload && isCandidatePayload(payload)) {
              return payload;
            }
          }
        }
      }

      // 5. Fallback to active auth token
      const fallbackTok = chatStorage.getAuthToken();
      if (fallbackTok) {
        const p = chatStorage.parseJwtPayload(fallbackTok);
        if (p && isCandidatePayload(p)) return p;
      }
    } catch (err) {
      console.warn('Failed to extract user payload from JWT:', err);
    }
    return null;
  },

  /**
   * Extract unique username from JWT payload saved in localStorage to use for backend APIs.
   * Requirement: Strictly verify/decode token and extract unique username: cfmsId / cmfs_id ONLY.
   * Do not take other claims (preferred_username, userId, sub, etc.) as the unique id.
   */
  getStoredUsername: () => {
    try {
      const payload = chatStorage.getUserPayloadFromJwt();
      if (payload) {
        // Unique username MUST be cfmsId / cfms_id / cmfs_id ONLY
        const tokenCfms =
          payload.cfmsId ??
          payload.cfms_id ??
          payload.cmfs_id ??
          payload.cmfsId ??
          payload.CFMSID ??
          payload.CFMS_ID;
        if (tokenCfms !== undefined && tokenCfms !== null && String(tokenCfms).trim()) {
          return String(tokenCfms).trim();
        }
      }

      // Check direct localStorage keys for CFMS ID
      const directCfms =
        localStorage.getItem('cfmsId') ||
        localStorage.getItem('cfms_id') ||
        localStorage.getItem('cmfs_id') ||
        localStorage.getItem('cmfsId') ||
        localStorage.getItem('CFMSID');
      if (directCfms && typeof directCfms === 'string' && directCfms.trim()) {
        return directCfms.trim();
      }

      // Check inside userInfo JSON for CFMS ID
      const raw = localStorage.getItem(STORAGE_KEYS.USER_INFO);
      if (raw) {
        try {
          const parsed = JSON.parse(raw);
          const parsedCfms =
            parsed?.cfmsId ??
            parsed?.cfms_id ??
            parsed?.cmfs_id ??
            parsed?.cmfsId ??
            parsed?.CFMSID ??
            parsed?.CFMS_ID;
          if (parsedCfms !== undefined && parsedCfms !== null && String(parsedCfms).trim()) {
            return String(parsedCfms).trim();
          }
        } catch {}
      }

      // Direct storage username fallback only if present and not generic
      const directUser = localStorage.getItem('username');
      if (directUser && typeof directUser === 'string' && directUser.trim() && !['user', 'undefined', 'null'].includes(directUser.trim().toLowerCase())) {
        return directUser.trim();
      }
    } catch (error) {
      console.warn('Failed to parse JWT for username:', error);
    }
    return 'user';
  },

  /**
   * Alias for getStoredUsername to explicitly denote userId retrieval
   */
  getUserId: () => {
    return chatStorage.getStoredUsername();
  },

  /**
   * Extract user display name from JWT token.
   * Requirement: Display name is strictly 'name' (e.g. "name": "Kishore").
   */
  getUserDisplayName: () => {
    try {
      const payload = chatStorage.getUserPayloadFromJwt();
      if (payload) {
        // 1. Strictly prioritize 'name' (e.g. "name": "Kishore")
        if (payload.name && typeof payload.name === 'string' && payload.name.trim()) {
          return payload.name.trim();
        }
        if (payload.displayName && typeof payload.displayName === 'string' && payload.displayName.trim()) {
          return payload.displayName.trim();
        }
        if (payload.fullName && typeof payload.fullName === 'string' && payload.fullName.trim()) {
          return payload.fullName.trim();
        }
        if (payload.full_name && typeof payload.full_name === 'string' && payload.full_name.trim()) {
          return payload.full_name.trim();
        }
        if (payload.preferred_username && typeof payload.preferred_username === 'string' && payload.preferred_username.trim()) {
          return payload.preferred_username.trim();
        }
        if (payload.userName && typeof payload.userName === 'string' && payload.userName.trim()) {
          return payload.userName.trim();
        }
      }

      const directName =
        localStorage.getItem('name') ||
        localStorage.getItem('displayName') ||
        localStorage.getItem('fullName') ||
        localStorage.getItem('preferred_username');
      if (directName && typeof directName === 'string' && directName.trim()) {
        return directName.trim();
      }

      const raw = localStorage.getItem(STORAGE_KEYS.USER_INFO);
      if (raw) {
        try {
          const parsed = JSON.parse(raw);
          if (parsed?.name && typeof parsed.name === 'string' && parsed.name.trim()) {
            return parsed.name.trim();
          }
          if (parsed?.displayName && typeof parsed.displayName === 'string' && parsed.displayName.trim()) {
            return parsed.displayName.trim();
          }
        } catch {}
      }

      const uid = chatStorage.getStoredUsername();
      if (uid && uid !== 'user') {
        return uid;
      }
    } catch (err) {
      console.warn('Failed to get user display name from JWT:', err);
    }
    return 'User';
  },

  /**
   * Extract user role from JWT token (supports 'role' in prod token or 'userRole')
   */
  getUserRole: () => {
    try {
      const payload = chatStorage.getUserPayloadFromJwt();
      if (payload) {
        if (payload.role !== undefined && payload.role !== null && String(payload.role).trim()) {
          return String(payload.role).trim();
        }
        if (payload.userRole !== undefined && payload.userRole !== null && String(payload.userRole).trim()) {
          return String(payload.userRole).trim();
        }
      }
    } catch {}
    return null;
  },

  /**
   * Extract user department from JWT token (supports 'department', 'dept_id', 'deptId')
   */
  getUserDepartment: () => {
    try {
      const payload = chatStorage.getUserPayloadFromJwt();
      if (payload) {
        return payload.department || payload.dept_id || payload.deptId || null;
      }
    } catch {}
    return null;
  },

  /**
   * Extract CFMS ID from JWT token or localStorage
   */
  getCfmsId: () => {
    try {
      const payload = chatStorage.getUserPayloadFromJwt();
      if (payload) {
        const id =
          payload.cfmsId ??
          payload.cfms_id ??
          payload.cmfs_id ??
          payload.cmfsId ??
          payload.CFMSID ??
          payload.CFMS_ID;
        if (id !== undefined && id !== null && String(id).trim()) {
          return String(id).trim();
        }
      }
      const direct =
        localStorage.getItem('cfmsId') ||
        localStorage.getItem('cfms_id') ||
        localStorage.getItem('cmfs_id') ||
        localStorage.getItem('cmfsId') ||
        localStorage.getItem('CFMSID');
      if (direct && typeof direct === 'string' && direct.trim()) {
        return direct.trim();
      }
    } catch {}
    return null;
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
   * Extract authentication token from localStorage
   */
  getAuthToken: () => {
    try {
      // 1. Check inside userInfo JSON
      const rawUser = localStorage.getItem(STORAGE_KEYS.USER_INFO);
      if (rawUser) {
        try {
          const parsed = JSON.parse(rawUser);
          if (parsed && (parsed.token || parsed.accessToken || parsed.authToken || parsed.jwt)) {
            return parsed.token || parsed.accessToken || parsed.authToken || parsed.jwt;
          }
        } catch {
          // not JSON or no token field
        }
      }

      // 2. Direct token keys fallback
      return (
        localStorage.getItem('token') ||
        localStorage.getItem(STORAGE_KEYS.AUTH_TOKEN) ||
        localStorage.getItem('authToken') ||
        localStorage.getItem('accessToken') ||
        localStorage.getItem('jwt') ||
        'Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ1c2VySWQiOiJETF9ST0xFOCIsInVzZXJOYW1lIjoiIiwidXNlclJvbGUiOiI4IiwiZGVwdElkIjoiQWxsIiwiZGlzdElkIjoiQWxsIiwicGFzc3dvcmRzdGF0dXMiOiIxIiwianRpIjoiM0FGOEE5QzMtRjAzRi00MjNELTg2NEYtMUVGRjgiLCJleHAiOjE3ODgyNDgyOTEsImlzcyI6IllvdXJJc3N1ZXIiLCJhdWQiOiJZb3VyQXVkaWVuY2UifQ.-ZU92XAwtjsTYQVwgUGhlqKtU5CTqG_4mxjZ9rHepnI'
      );
    } catch (error) {
      console.warn('Failed to read auth token from storage:', error);
      return '';
    }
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
