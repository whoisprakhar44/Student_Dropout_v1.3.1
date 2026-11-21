/**
 * Universal API Client
 *
 * Central fetch wrapper for all chatbot backend communication.
 * - Resolves the auth token from `localStorage.getItem('ssoAccessToken')`
 * - Strips any redundant 'Bearer ' prefixes and quotes
 * - Decodes JWT directly:
 *   - "cfmsId" is the unique ID (e.g. "9949030496")
 *   - "name" is the visible display name (e.g. "Kishore")
 * - Automatically attaches `Authorization: Bearer <token>` to requests
 *
 * All services route their HTTP calls through `apiFetch()`.
 */

/**
 * Clean leading 'Bearer ' prefixes and quotes from a token string.
 *
 * @param {string} token - Raw token string
 * @returns {string} Clean token without 'Bearer ' prefix
 */
export const cleanTokenString = (token) => {
    if (!token || typeof token !== 'string') return '';
    return token.trim().replace(/^["']+|["']+$/g, '').replace(/^(Bearer\s+)+/i, '').trim();
};

/**
 * Resolve the active auth token from localStorage (strictly 'ssoAccessToken').
 *
 * @returns {string} Clean token string
 */
export const getAuthToken = () => {
    try {
        const stored = localStorage.getItem('ssoAccessToken');
        if (stored && typeof stored === 'string' && stored.trim()) {
            return cleanTokenString(stored);
        }
    } catch (error) {
        console.warn('Failed to read ssoAccessToken from localStorage:', error);
    }

    return cleanTokenString(import.meta.env?.VITE_DEFAULT_AUTH_TOKEN || '');
};

/**
 * Safely parse and decode a JWT payload without external dependencies.
 * Handles base64url encoding, UTF-8 strings, and padding correction.
 *
 * @param {string} token - Raw JWT string
 * @returns {Object|null} Decoded payload object or null
 */
export const parseJwtPayload = (token) => {
    if (!token) return null;
    try {
        const clean = cleanTokenString(token);
        const parts = clean.split('.');
        if (parts.length < 2) return null;
        let base64 = parts[1].replace(/-/g, '+').replace(/_/g, '/');
        while (base64.length % 4) {
            base64 += '=';
        }
        const binary = atob(base64);
        const bytes = new Uint8Array(binary.length);
        for (let i = 0; i < binary.length; i++) {
            bytes[i] = binary.charCodeAt(i);
        }
        return JSON.parse(new TextDecoder('utf-8').decode(bytes));
    } catch {
        return null;
    }
};

/**
 * Extract decoded claims from the active authentication token (ssoAccessToken).
 *
 * @returns {Object|null}
 */
export const getTokenPayload = () => {
    try {
        const rawToken = getAuthToken();
        const payload = parseJwtPayload(rawToken);
        if (payload && typeof payload === 'object') {
            if (payload.name) {
                localStorage.setItem('name', String(payload.name).trim());
            }
            if (payload.cfmsId) {
                localStorage.setItem('cfmsId', String(payload.cfmsId).trim());
            }
            return payload;
        }
    } catch (e) {
        console.warn('Failed to decode token payload:', e);
    }
    return null;
};

/**
 * Extract the user's name strictly from decoded token (e.g. "name": "Kishore").
 *
 * @returns {string} The resolved user name or empty string
 */
export const getUserName = () => {
    const payload = getTokenPayload();
    if (payload?.name && typeof payload.name === 'string' && payload.name.trim()) {
        return payload.name.trim();
    }
    const direct = localStorage.getItem('name');
    if (direct && direct.trim() && direct.trim().toLowerCase() !== 'user') {
        return direct.trim();
    }
    return '';
};

/**
 * Resolve unique user identifier strictly using cfmsId.
 *
 * @returns {string} The resolved cfmsId or empty string
 */
export const getCmfsId = () => {
    const payload = getTokenPayload();
    const id = payload?.cfmsId ?? payload?.cfms_id;
    if (id !== undefined && id !== null && String(id).trim()) {
        return String(id).trim();
    }
    const direct = localStorage.getItem('cfmsId') || localStorage.getItem('cfms_id');
    if (direct && direct.trim() && direct.trim().toLowerCase() !== 'user') {
        return direct.trim();
    }
    return '';
};

/**
 * Resolve the effective username to send in backend requests.
 * Uses the decoded token 'name' (e.g. "Kishore") or 'cfmsId'.
 *
 * @returns {string}
 */
export const getEffectiveUsername = () => {
    return getUserName() || getCmfsId() || 'user';
};

/**
 * Build standard request headers including the Authorization bearer token.
 * Guarantees exactly ONE 'Bearer ' prefix is attached.
 *
 * @param {Object} [extraHeaders] - Optional extra headers to merge in
 * @returns {Object} Headers object ready for fetch
 */
export const getAuthHeaders = (extraHeaders = {}) => {
    const cleanToken = getAuthToken();
    const userName = getUserName();
    const cfmsId = getCmfsId();
    const headers = {
        'Content-Type': 'application/json',
        Accept: 'application/json',
        ...extraHeaders,
    };

    if (cleanToken) {
        headers['Authorization'] = `Bearer ${cleanToken}`;
    }
    if (userName) {
        headers['X-Username'] = encodeURIComponent(userName);
    }
    if (cfmsId) {
        headers['X-User-Id'] = encodeURIComponent(cfmsId);
    }

    return headers;
};

/**
 * Universal fetch wrapper — merges auth headers into any fetch call.
 *
 * @param {string} url - Request URL
 * @param {Object} [options] - Standard fetch options (method, body, signal, headers, ...)
 * @returns {Promise<Response>} Fetch response
 */
export const apiFetch = (url, options = {}) => {
    const { headers, ...rest } = options;
    return fetch(url, {
        ...rest,
        headers: getAuthHeaders(headers),
    });
};

export const get = (url, options = {}) => apiFetch(url, { ...options, method: 'GET' });

export const post = (url, body, options = {}) => apiFetch(url, {
    ...options,
    method: 'POST',
    body: typeof body === 'string' ? body : JSON.stringify(body),
});

export const apiClient = {
    cleanTokenString,
    getAuthToken,
    parseJwtPayload,
    getTokenPayload,
    getUserName,
    getCmfsId,
    getEffectiveUsername,
    getAuthHeaders,
    apiFetch,
    get,
    post,
};

export default apiClient;


