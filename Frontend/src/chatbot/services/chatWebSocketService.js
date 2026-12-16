import { WS_CONNECTION_STATUS, PLANNER_STEPS } from '../constants/chatbotConstants';
import { chatStorage } from './chatStorage';
import { getAuthToken, cleanTokenString, getCmfsId, getUserName, getEffectiveUsername } from './apiClient';

/**
 * Resolves the appropriate WebSocket URL from environment variables or falls back intelligently
 */
export const resolveWebSocketUrl = () => {
  const explicitWsUrl = import.meta.env?.VITE_CHATBOT_WS_URL;
  if (explicitWsUrl && typeof explicitWsUrl === 'string' && explicitWsUrl.trim().length > 0) {
    return explicitWsUrl.trim();
  }

  const apiUrl = import.meta.env?.VITE_CHATBOT_API_URL;
  if (apiUrl && typeof apiUrl === 'string' && apiUrl.trim().length > 0) {
    try {
      const parsed = new URL(apiUrl.trim());
      const wsProtocol = parsed.protocol === 'https:' ? 'wss:' : 'ws:';
      
      // Replace /ask with /ws or append /ws
      let pathname = parsed.pathname || '/';
      if (pathname.endsWith('/ask') || pathname.endsWith('/ask/')) {
        pathname = pathname.replace(/\/ask\/?$/, '/ws');
      } else if (!pathname.endsWith('/ws')) {
        pathname = pathname.endsWith('/') ? `${pathname}ws` : `${pathname}/ws`;
      }
      return `${wsProtocol}//${parsed.host}${pathname}`;
    } catch {
      // If URL parsing fails, convert simple prefixes
      return apiUrl.replace(/^https?:\/\//i, (match) => (match.toLowerCase().startsWith('https') ? 'wss://' : 'ws://'));
    }
  }

  // Fallback local dev
  const isHttps = typeof window !== 'undefined' && window.location.protocol === 'https:';
  return isHttps ? 'wss://localhost:8000/ws' : 'ws://localhost:8000/ws';
};

class ChatWebSocketService {
  constructor() {
    this.ws = null;
    this.wsUrl = resolveWebSocketUrl();
    this.status = WS_CONNECTION_STATUS.DISCONNECTED;
    this.pendingRequests = new Map(); // requestId -> { resolve, reject, onProgress, timeoutId }
    this.statusListeners = new Set();
    this.progressListeners = new Set();
    this.reconnectTimer = null;
    this.reconnectAttempts = 0;
    this.maxReconnectDelay = 10000;
    this.pingIntervalId = null;
    this.isExplicitlyClosed = false;
    this.authHeaders = null;
  }

  /**
   * Subscribe to connection status transitions
   * @param {Function} callback (status: WS_CONNECTION_STATUS) => void
   * @returns {Function} Unsubscribe function
   */
  onStatusChange(callback) {
    this.statusListeners.add(callback);
    callback(this.status);
    return () => this.statusListeners.delete(callback);
  }

  /**
   * Subscribe to all live planner progress stream events
   * @param {Function} callback (event: Object) => void
   * @returns {Function} Unsubscribe function
   */
  onPlannerProgress(callback) {
    this.progressListeners.add(callback);
    return () => this.progressListeners.delete(callback);
  }

  _setStatus(newStatus) {
    if (this.status !== newStatus) {
      this.status = newStatus;
      this.statusListeners.forEach((listener) => {
        try {
          listener(newStatus);
        } catch (e) {
          console.warn('[WS] Status listener error:', e);
        }
      });
    }
  }

  /**
   * Connect to WebSocket backend
   */
  connect() {
    if (this.ws && (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING)) {
      return;
    }

    this.isExplicitlyClosed = false;
    let url = resolveWebSocketUrl();
    const rawToken = getAuthToken();
    const cleanToken = cleanTokenString(rawToken);
    // CWE-598 remediation: Do not expose tokens in WebSocket URL query strings.
    this.wsUrl = url;
    this._setStatus(WS_CONNECTION_STATUS.CONNECTING);

    try {
      // Pass token via Sec-WebSocket-Protocol or authenticate via initial frame
      const subprotocols = cleanToken ? ['bearer', cleanToken] : [];
      try {
        this.ws = subprotocols.length ? new WebSocket(this.wsUrl, subprotocols) : new WebSocket(this.wsUrl);
      } catch (protoErr) {
        this.ws = new WebSocket(this.wsUrl);
      }

      this.ws.onopen = () => {
        this.reconnectAttempts = 0;
        this._setStatus(WS_CONNECTION_STATUS.CONNECTED);
        this._startHeartbeat();
        // Send initial auth message if token present (CWE-598 safe)
        if (cleanToken && this.ws && this.ws.readyState === WebSocket.OPEN) {
          try {
            this.ws.send(JSON.stringify({
              action: 'auth',
              token: cleanToken,
              ssoAccessToken: cleanToken,
            }));
          } catch (_) {}
        }
      };

      this.ws.onmessage = (event) => {
        this._handleIncomingMessage(event);
      };

      this.ws.onerror = (err) => {
        console.warn('[WS] Socket encounter error:', err);
        this._setStatus(WS_CONNECTION_STATUS.ERROR);
      };

      this.ws.onclose = (event) => {
        this._stopHeartbeat();
        this._setStatus(WS_CONNECTION_STATUS.DISCONNECTED);
        
        // Reject all pending requests on unexpected disconnect
        this.pendingRequests.forEach((entry, reqId) => {
          if (entry.timeoutId) clearTimeout(entry.timeoutId);
          entry.reject(new Error(`WebSocket disconnected unexpectedly (code: ${event.code})`));
        });
        this.pendingRequests.clear();

        if (!this.isExplicitlyClosed) {
          this._scheduleReconnect();
        }
      };
    } catch (err) {
      console.warn('[WS] Connection creation failed:', err);
      this._setStatus(WS_CONNECTION_STATUS.ERROR);
      this._scheduleReconnect();
    }
  }

  _startHeartbeat() {
    this._stopHeartbeat();
    this.pingIntervalId = setInterval(() => {
      if (this.isConnected()) {
        try {
          this.ws.send(JSON.stringify({
            action: 'ws_ping',
            request_id: `ping_${Date.now()}`
          }));
        } catch (e) {
          console.warn('[WS] Ping failed:', e);
        }
      }
    }, 25000);
  }

  _stopHeartbeat() {
    if (this.pingIntervalId) {
      clearInterval(this.pingIntervalId);
      this.pingIntervalId = null;
    }
  }

  _scheduleReconnect() {
    if (this.reconnectTimer) return;

    this.reconnectAttempts++;
    // Exponential backoff with jitter: 1s, 2s, 4s, ... max 10s
    const baseDelay = Math.min(1000 * Math.pow(1.5, this.reconnectAttempts - 1), this.maxReconnectDelay);
    const delay = baseDelay + Math.random() * 500;

    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      if (!this.isExplicitlyClosed && !this.isConnected()) {
        this.connect();
      }
    }, delay);
  }

  /**
   * Disconnect cleanly
   */
  disconnect() {
    this.isExplicitlyClosed = true;
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    this._stopHeartbeat();

    if (this.ws) {
      try {
        this.ws.close(1000, 'Client closed connection');
      } catch {
        // ignore
      }
      this.ws = null;
    }
    this._setStatus(WS_CONNECTION_STATUS.DISCONNECTED);
  }

  isConnected() {
    return this.ws && this.ws.readyState === WebSocket.OPEN;
  }

  /**
   * Ensures WebSocket is connected and open before proceeding.
   * If currently connecting or closed, waits up to maxWaitMs for open state.
   * 
   * @param {number} [maxWaitMs=5000] - Maximum milliseconds to wait for connection
   * @returns {Promise<boolean>} True if open and ready
   */
  async ensureConnected(maxWaitMs = 5000) {
    if (this.isConnected()) return true;

    // Trigger connection if not already connecting
    if (!this.ws || this.ws.readyState === WebSocket.CLOSED || this.ws.readyState === WebSocket.CLOSING) {
      this.connect();
    }

    if (this.isConnected()) return true;

    return new Promise((resolve) => {
      let timer = null;
      let unsub = null;

      const cleanup = () => {
        if (timer) {
          clearTimeout(timer);
          timer = null;
        }
        if (unsub) {
          unsub();
          unsub = null;
        }
      };

      timer = setTimeout(() => {
        cleanup();
        resolve(this.isConnected());
      }, maxWaitMs);

      unsub = this.onStatusChange((s) => {
        if (s === WS_CONNECTION_STATUS.CONNECTED) {
          cleanup();
          resolve(true);
        }
      });
    });
  }

  /**
   * Handle server-to-client frames
   */
  _handleIncomingMessage(event) {
    try {
      const msg = JSON.parse(event.data);
      if (!msg || typeof msg !== 'object') return;

      const { type, action, request_id, status, step, message, data, queue_position } = msg;

      // 1. Heartbeat Pong
      if (type === 'pong' || action === 'ws_ping' || action === 'ping') {
        return;
      }

      // Robust request ID resolution (supports request_id, requestId, job_id, target_request_id, or single active request)
      const targetReqId = request_id
        || msg.requestId
        || msg.job_id
        || msg.target_request_id
        || (request_id && this.pendingRequests.has(request_id) ? request_id : null)
        || (this.pendingRequests.size === 1 ? this.pendingRequests.keys().next().value : null);

      // Refresh sliding inactivity timer whenever any packet arrives for this request
      if (targetReqId && this.pendingRequests.has(targetReqId)) {
        const entry = this.pendingRequests.get(targetReqId);
        if (typeof entry.resetTimer === 'function') {
          entry.resetTimer();
        }
      }

      // 2. Real-time Status / Planner progress stream
      if (type === 'status' || type === 'progress') {
        const progressEvent = {
          requestId: targetReqId || request_id,
          action,
          status,
          step: step || status,
          message: message || '',
          queuePosition: queue_position,
          data: data || {},
          timestamp: new Date().toISOString(),
        };

        // Notify specific request progress callback
        if (targetReqId && this.pendingRequests.has(targetReqId)) {
          const entry = this.pendingRequests.get(targetReqId);
          if (typeof entry.onProgress === 'function') {
            entry.onProgress(progressEvent);
          }
        }

        // Notify global progress subscribers
        this.progressListeners.forEach((listener) => {
          try {
            listener(progressEvent);
          } catch (e) {
            console.warn('[WS] Progress listener error:', e);
          }
        });
        return;
      }

      // 3. Final Result Frame
      if (type === 'result') {
        if (targetReqId && this.pendingRequests.has(targetReqId)) {
          const entry = this.pendingRequests.get(targetReqId);
          if (entry.timeoutId) clearTimeout(entry.timeoutId);
          this.pendingRequests.delete(targetReqId);

          entry.resolve(msg);
        }
        return;
      }

      // 4. Error Frame
      if (type === 'error') {
        if (targetReqId && this.pendingRequests.has(targetReqId)) {
          const entry = this.pendingRequests.get(targetReqId);
          if (entry.timeoutId) clearTimeout(entry.timeoutId);
          this.pendingRequests.delete(targetReqId);

          entry.reject(new Error(msg.detail || msg.message || 'WebSocket request failed'));
        }
      }
    } catch (err) {
      console.error('[WS] Failed to parse message frame:', err, event.data);
    }
  }

  /**
   * Send action envelope over WebSocket with Promise resolution, sliding inactivity timer, and AbortSignal support
   * 
   * @param {string} action - Action name (e.g. 'ws_ask', 'ws_history', 'ws_cancel')
   * @param {Object} payload - Parameters for action
   * @param {Object} [options]
   * @param {Function} [options.onProgress] - Live step callback
   * @param {AbortSignal} [options.signal] - Abort controller signal
   * @param {number} [options.timeoutMs] - Request inactivity timeout in milliseconds (default: 180000ms / 3 mins)
   * @returns {Promise<Object>} Server response frame
   */
  async sendAction(action, payload = {}, options = {}) {
    const { onProgress, signal, timeoutMs = 180000 } = options;

    if (!this.isConnected()) {
      const connected = await this.ensureConnected(5000);
      if (!connected) {
        throw new Error('WebSocket is not connected');
      }
    }

    const requestId = payload.request_id || `req_${Date.now()}_${Math.random().toString(36).substring(2, 8)}`;
    const tokenName = getUserName() || '';
    const cfmsId = getCmfsId() || '';
    const resolvedUser = cfmsId || tokenName || payload.username || 'user';

    const rawToken = getAuthToken();
    const cleanToken = cleanTokenString(rawToken);

    const frame = {
      action,
      ...payload,
      request_id: requestId,
      username: resolvedUser,
      name: tokenName || payload.name || undefined,
      cfmsId: cfmsId || undefined,
      ...(cleanToken ? { token: cleanToken, ssoAccessToken: cleanToken } : {}),
    };

    return new Promise((resolve, reject) => {
      let timeoutId = null;

      // Sliding Inactivity Timer: Resets on every status/progress message received from the server
      const resetInactivityTimer = () => {
        if (timeoutId) {
          clearTimeout(timeoutId);
          timeoutId = null;
        }
        if (timeoutMs > 0) {
          timeoutId = setTimeout(() => {
            if (this.pendingRequests.has(requestId)) {
              this.pendingRequests.delete(requestId);
              reject(new Error(`WebSocket request timed out after ${Math.round(timeoutMs / 1000)}s of inactivity`));
            }
          }, timeoutMs);
        }
      };

      // Start initial timer
      resetInactivityTimer();

      // Handle abort signal
      if (signal) {
        if (signal.aborted) {
          if (timeoutId) clearTimeout(timeoutId);
          return reject(new Error('Query request was cancelled.'));
        }

        signal.addEventListener('abort', () => {
          if (this.pendingRequests.has(requestId)) {
            if (timeoutId) clearTimeout(timeoutId);
            this.pendingRequests.delete(requestId);
            // Proactively notify backend of cancellation
            this.sendAction('ws_cancel', { target_request_id: requestId }).catch(() => {});
            reject(new Error('Query request was cancelled.'));
          }
        }, { once: true });
      }

      this.pendingRequests.set(requestId, {
        resolve,
        reject,
        onProgress,
        get timeoutId() { return timeoutId; },
        resetTimer: resetInactivityTimer,
        action,
        startTime: Date.now(),
      });

      try {
        this.ws.send(JSON.stringify(frame));
      } catch (err) {
        if (timeoutId) clearTimeout(timeoutId);
        this.pendingRequests.delete(requestId);
        reject(err);
      }
    });
  }

  /**
   * Action Shorthand Helpers
   */
  ask({ question, sessionId, username, requestId, onProgress, signal, layer = 'curated', department = null }) {
    const name = getUserName() || chatStorage.getUserDisplayName() || '';
    const cfmsId = getCmfsId() || chatStorage.getCfmsId() || '';
    const user =
      (cfmsId)
        ? cfmsId
        : ((username && !['user', 'undefined', 'null'].includes(username.toLowerCase()))
          ? username
          : (name || chatStorage.getStoredUsername()));

    return this.sendAction('ws_ask', {
      question,
      session_id: sessionId,
      username: user,
      name: name || undefined,
      displayName: name || undefined,
      display_name: name || undefined,
      userId: cfmsId || user,
      user_id: cfmsId || user,
      cfmsId: cfmsId || undefined,
      cfms_id: cfmsId || undefined,
      cmfs_id: cfmsId || undefined,
      request_id: requestId,
      layer,
      department,
    }, { onProgress, signal });
  }

  cancel(targetRequestId) {
    const name = getUserName() || chatStorage.getUserDisplayName() || '';
    const cfmsId = getCmfsId() || chatStorage.getCfmsId() || '';
    const user = cfmsId || name || chatStorage.getStoredUsername();
    return this.sendAction('ws_cancel', {
      target_request_id: targetRequestId,
      username: user,
      name: name || undefined,
      userId: cfmsId || user,
    });
  }

  getHistory(username, layer = 'curated', department = null) {
    const name = getUserName() || chatStorage.getUserDisplayName() || '';
    const cfmsId = getCmfsId() || chatStorage.getCfmsId() || '';
    const user =
      cfmsId
        ? cfmsId
        : ((username && !['user', 'undefined', 'null'].includes(username.toLowerCase()))
          ? username
          : (name || chatStorage.getStoredUsername()));

    return this.sendAction('ws_history', {
      username: user,
      name: name || undefined,
      userId: cfmsId || user,
      user_id: cfmsId || user,
      cfmsId: cfmsId || undefined,
      cfms_id: cfmsId || undefined,
      layer,
      department,
    });
  }

  getSessionHistory(sessionId, username, layer = 'curated', department = null, options = {}) {
    const name = getUserName() || chatStorage.getUserDisplayName() || '';
    const cfmsId = getCmfsId() || chatStorage.getCfmsId() || '';
    const user =
      cfmsId
        ? cfmsId
        : ((username && !['user', 'undefined', 'null'].includes(username.toLowerCase()))
          ? username
          : (name || chatStorage.getStoredUsername()));

    return this.sendAction('ws_history_session', {
      session_id: sessionId,
      username: user,
      name: name || undefined,
      userId: cfmsId || user,
      user_id: cfmsId || user,
      cfmsId: cfmsId || undefined,
      cfms_id: cfmsId || undefined,
      layer,
      department,
      limit: options.limit !== undefined ? options.limit : undefined,
      before_id: options.before_id || options.beforeId || undefined,
      offset: options.offset !== undefined ? options.offset : undefined,
    });
  }

  deleteSession(sessionId, username, layer = 'curated', department = null) {
    const name = getUserName() || chatStorage.getUserDisplayName() || '';
    const cfmsId = getCmfsId() || chatStorage.getCfmsId() || '';
    const user =
      cfmsId
        ? cfmsId
        : ((username && !['user', 'undefined', 'null'].includes(username.toLowerCase()))
          ? username
          : (name || chatStorage.getStoredUsername()));

    return this.sendAction('ws_delete_session', {
      session_id: sessionId,
      username: user,
      name: name || undefined,
      userId: cfmsId || user,
      user_id: cfmsId || user,
      layer,
      department,
    });
  }

  clearAllHistory(username, layer = 'curated', department = null) {
    const name = getUserName() || chatStorage.getUserDisplayName() || '';
    const cfmsId = getCmfsId() || chatStorage.getCfmsId() || '';
    const user =
      cfmsId
        ? cfmsId
        : ((username && !['user', 'undefined', 'null'].includes(username.toLowerCase()))
          ? username
          : (name || chatStorage.getStoredUsername()));

    return this.sendAction('ws_clear_history', {
      username: user,
      name: name || undefined,
      userId: cfmsId || user,
      user_id: cfmsId || user,
      layer,
      department,
    });
  }

  getSuggestions(limit = 50) {
    return this.sendAction('ws_suggestions', { limit });
  }

  getSuggestionsMeta() {
    return this.sendAction('ws_suggestions_meta', {});
  }

  renderChart(chartType, data) {
    return this.sendAction('ws_chart', { chart_type: chartType, data });
  }
}

export const chatWebSocketService = new ChatWebSocketService();
export default chatWebSocketService;
