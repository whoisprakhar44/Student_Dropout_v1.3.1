import React, { createContext, useState, useEffect, useCallback, useMemo, useRef } from 'react';
import {
  VIEW_MODES,
  ROLES,
  INITIAL_WELCOME_MESSAGE,
  INITIAL_SCHEMA_WELCOME_MESSAGE,
  INITIAL_PENSION_SCHEMA_WELCOME_MESSAGE,
  INITIAL_TRANSPORT_SCHEMA_WELCOME_MESSAGE,
  INITIAL_CIVIL_SUPPLIES_SCHEMA_WELCOME_MESSAGE,
  INITIAL_GSWS_SCHEMA_WELCOME_MESSAGE,
  INITIAL_STUDENT_DROPOUT_SCHEMA_WELCOME_MESSAGE,
  SUGGESTION_LAYOUTS,
  WS_CONNECTION_STATUS,
  CHAT_LAYERS,
  DEFAULT_LAYER,
  DEFAULT_DEPARTMENT,
  SCHEMA_DEPARTMENTS,
  isDevToolsRestricted
} from './constants/chatbotConstants';
import { chatStorage } from './services/chatStorage';
import { chatbotApi } from './services/chatbotApi';
import { chatWebSocketService } from './services/chatWebSocketService';
import { suggestionsService } from './services/suggestionsService';
import { speechService } from './services/speechService';

export const ChatbotContext = createContext(null);

const _mergeSessionsFromBackend = (prev, backendList, targetLayer, deptFilterList = null, inFlightMap = null) => {
  const prevById = new Map((prev || []).map(s => [s.id, s]));
  const backendIds = new Set(backendList.map(b => b.id));

  const mergedBackend = backendList.map(bs => {
    const existing = prevById.get(bs.id);
    const hasLoadedMsgs = Boolean(
      existing &&
      Array.isArray(existing.messages) &&
      (existing.messages.length > 1 || existing.messages.some(m => m.role === ROLES.USER))
    );
    return {
      ...bs,
      department: bs.department ?? existing?.department ?? (targetLayer === CHAT_LAYERS.SCHEMA ? null : 'curated'),
      messages: hasLoadedMsgs ? existing.messages : bs.messages,
    };
  });

  const retainedLocal = (prev || []).filter(s => {
    if (backendIds.has(s.id)) return false;
    if (inFlightMap && inFlightMap[s.id]) return true;
    const sLayer = s.layer || CHAT_LAYERS.CURATED;
    if (sLayer !== targetLayer) return true;

    // In schema mode filtered by active departments, keep sessions belonging to other departments
    if (targetLayer === CHAT_LAYERS.SCHEMA && Array.isArray(deptFilterList) && deptFilterList.length > 0) {
      const sDepts = String(s.department || '').split(',').map(d => d.trim()).filter(Boolean);
      const belongsToCurrentFilter = sDepts.length === 0 || sDepts.some(d => deptFilterList.includes(d));
      if (!belongsToCurrentFilter) return true;
    }

    // Keep brand-new unsaved local session (welcome message only)
    const msgs = Array.isArray(s.messages) ? s.messages : [];
    const hasSavedTurns = msgs.some(m => m.role === ROLES.USER) || msgs.length > 1;
    return !hasSavedTurns;
  });

  return [...mergedBackend, ...retainedLocal];
};

export const ChatbotProvider = ({ children, initialLayer, schemaEnabled }) => {
  // 1. Initial State Hydration from localStorage & Props
  const [viewMode, setViewMode] = useState(() => chatStorage.getViewMode());
  const [activeLayer, setActiveLayerState] = useState(() => {
    return initialLayer || chatStorage.getActiveLayer() || DEFAULT_LAYER;
  });

  const [activeDepartments, setActiveDepartmentsState] = useState(() => {
    const validIds = new Set(SCHEMA_DEPARTMENTS.map(d => d.id));
    const raw = chatStorage.getActiveDepartment() || DEFAULT_DEPARTMENT;
    const list = Array.isArray(raw) ? raw : String(raw).split(',');
    const filtered = list.map(s => String(s).trim()).filter(s => validIds.has(s));
    return filtered.length > 0 ? filtered : [DEFAULT_DEPARTMENT];
  });

  const activeDepartment = useMemo(() => activeDepartments.join(','), [activeDepartments]);

  // SDUI Privileges state (includes table export, copy permissions, copy protection, devtools protection)
  const [sduiPrivileges, setSduiPrivilegesState] = useState(() => {
    const privs = chatStorage.getSduiPrivileges();
    if (schemaEnabled !== undefined) {
      privs.isSchemaEnabled = Boolean(schemaEnabled);
    }
    return privs;
  });

  const [isSchemaEnabled, setIsSchemaEnabledState] = useState(() => {
    if (schemaEnabled !== undefined) return Boolean(schemaEnabled);
    return chatStorage.getIsSchemaEnabled();
  });

  const [securityToast, setSecurityToast] = useState(null);
  const [isDevToolsOpen, setIsDevToolsOpen] = useState(false);
  const [isSecurityViolationActive, setIsSecurityViolationActive] = useState(false);
  const securityToastTimeoutRef = useRef(null);
  const isInitialMountRef = useRef(true);
  const fullscreenHistoryPushedRef = useRef(false);

  const [sessions, setSessions] = useState(() => chatStorage.getSessions());
  const [activeSessionId, setActiveSessionId] = useState(() => chatStorage.getActiveSessionId(chatStorage.getActiveLayer()));
  const [unreadCount, setUnreadCount] = useState(() => chatStorage.getUnreadCount());
  const [loadingSessions, setLoadingSessions] = useState({}); // { [sessionId]: true }
  const [sessionProgress, setSessionProgress] = useState({}); // { [sessionId]: progressObj }
  const [connectionStatus, setConnectionStatus] = useState(chatWebSocketService.status);
  const [username, setUsernameState] = useState(() => chatStorage.getStoredUsername());
  const [userDisplayName, setUserDisplayNameState] = useState(() => chatStorage.getUserDisplayName());

  // Listen for storage and focus events (e.g. login / token updates in other tabs or components)
  useEffect(() => {
    const syncUser = () => {
      const u = chatStorage.getStoredUsername();
      const n = chatStorage.getUserDisplayName();
      setUsernameState(u);
      setUserDisplayNameState(n);
    };

    // Immediate sync on mount
    syncUser();

    window.addEventListener('storage', syncUser);
    window.addEventListener('focus', syncUser);
    document.addEventListener('visibilitychange', syncUser);
    return () => {
      window.removeEventListener('storage', syncUser);
      window.removeEventListener('focus', syncUser);
      document.removeEventListener('visibilitychange', syncUser);
    };
  }, []);
  const [suggestionLayout, setSuggestionLayoutState] = useState(() => {
    return chatStorage.getSuggestionLayout() || (import.meta.env?.VITE_SUGGESTION_LAYOUT || SUGGESTION_LAYOUTS.HORIZONTAL).toLowerCase();
  });
  const [suggestionsDisabled, setSuggestionsDisabledState] = useState(
    () => suggestionsService.isSuggestionsDisabled()
  );
  const [inputText, setInputText] = useState('');
  const [activeRightView, setActiveRightView] = useState('chat'); // 'chat' | 'about'
  const [selectedSchemaGroup, setSelectedSchemaGroup] = useState(null);

  // Pagination state per session thread: { [sessionId]: { hasMore, nextBeforeId, totalTurns, isLoadingOlder } }
  const [sessionPagination, setSessionPagination] = useState({});

  const activeRequestsRef = useRef({}); // { [sessionId]: { requestId, controller } }

  // Derived loading & progress for active session
  const isLoading = Boolean(loadingSessions[activeSessionId]);
  const activeProgress = sessionProgress[activeSessionId] || null;

  const isSessionLoading = useCallback((sessionId) => {
    return Boolean(loadingSessions[sessionId]);
  }, [loadingSessions]);

  // Security Toast Trigger
  const showSecurityToast = useCallback((msg = '🔒 Content copy & export protection is enabled.') => {
    if (securityToastTimeoutRef.current) {
      clearTimeout(securityToastTimeoutRef.current);
    }
    setSecurityToast(msg);
    securityToastTimeoutRef.current = setTimeout(() => {
      setSecurityToast(null);
    }, 3200);
  }, []);


  // DevTools inspection privilege evaluation
  const isDevToolsProtected = useMemo(() => {
    return isDevToolsRestricted(sduiPrivileges);
  }, [sduiPrivileges]);

  // Derived Chatbot access privilege from SDUI
  const canAccessChatbot = (sduiPrivileges?.canAccessChatbot ?? sduiPrivileges?.allowChatbotAccess ?? true);

  // If user is allowed to use devtools, security lockout is strictly false
  const isChatDisabledBySecurity = Boolean(isDevToolsProtected && isSecurityViolationActive);

  // Reset DevTools security lockout
  const resetSecurityLock = useCallback(() => {
    setIsDevToolsOpen(false);
    setIsSecurityViolationActive(false);
  }, []);

  // Update SDUI Privileges dynamically
  const updateSduiPrivileges = useCallback((patch) => {
    setSduiPrivilegesState(prev => {
      const next = { ...prev, ...patch };
      chatStorage.saveSduiPrivileges(next);
      if (patch.isSchemaEnabled !== undefined) {
        setIsSchemaEnabledState(Boolean(patch.isSchemaEnabled));
        chatStorage.saveIsSchemaEnabled(Boolean(patch.isSchemaEnabled));
      }
      if (!isDevToolsRestricted(next)) {
        setIsDevToolsOpen(false);
        setIsSecurityViolationActive(false);
      }
      return next;
    });
  }, []);

  // When DevTools protection is turned off or user is allowed, automatically clear lockout
  useEffect(() => {
    if (!isDevToolsProtected) {
      setIsDevToolsOpen(false);
      setIsSecurityViolationActive(false);
    }
  }, [isDevToolsProtected]);

  // If chatbot access privilege is revoked, automatically close any open chat window
  useEffect(() => {
    if (canAccessChatbot === false && viewMode !== VIEW_MODES.CLOSED) {
      setViewMode(VIEW_MODES.CLOSED);
    }
  }, [canAccessChatbot, viewMode]);

  // If chat option is disabled by security violation (DevTools), automatically close chat
  useEffect(() => {
    if (isChatDisabledBySecurity && viewMode !== VIEW_MODES.CLOSED) {
      setViewMode(VIEW_MODES.CLOSED);
    }
  }, [isChatDisabledBySecurity, viewMode]);

  // Helper to construct a new session object
  const createSessionObject = useCallback((initialMessages = [], layer = activeLayer, department = activeDepartment) => {
    const newId = `session_${Date.now()}_${Math.random().toString(36).substr(2, 5)}`;
    const now = new Date().toISOString();
    const isSchema = layer === CHAT_LAYERS.SCHEMA || (typeof layer === 'string' && layer.startsWith('schema'));
    const effectiveDept = department || (isSchema ? DEFAULT_DEPARTMENT : null);
    let defaultWelcome = INITIAL_WELCOME_MESSAGE;
    if (isSchema) {
      if (effectiveDept === 'pension') {
        defaultWelcome = INITIAL_PENSION_SCHEMA_WELCOME_MESSAGE;
      } else if (effectiveDept === 'transport') {
        defaultWelcome = INITIAL_TRANSPORT_SCHEMA_WELCOME_MESSAGE;
      } else if (effectiveDept === 'civil_supplies_pdsrcms') {
        defaultWelcome = INITIAL_CIVIL_SUPPLIES_SCHEMA_WELCOME_MESSAGE;
      } else if (effectiveDept === 'gsws') {
        defaultWelcome = INITIAL_GSWS_SCHEMA_WELCOME_MESSAGE;
      } else if (effectiveDept === 'student_dropout_usecase') {
        defaultWelcome = INITIAL_STUDENT_DROPOUT_SCHEMA_WELCOME_MESSAGE;
      } else {
        defaultWelcome = INITIAL_SCHEMA_WELCOME_MESSAGE;
      }
    }

    const matchedDept = SCHEMA_DEPARTMENTS.find(d => d.id === effectiveDept);
    return {
      id: newId,
      title: isSchema
        ? (matchedDept ? `New ${matchedDept.shortName} Schema Query` : 'New Schema Query')
        : 'New Conversation',
      layer: layer || CHAT_LAYERS.CURATED,
      department: effectiveDept,
      createdAt: now,
      updatedAt: now,
      messages: initialMessages.length > 0 ? initialMessages : [{ ...defaultWelcome, sessionId: newId, layer: layer || CHAT_LAYERS.CURATED, department: effectiveDept }],
    };
  }, [activeLayer, activeDepartment]);

  // Derived sessions for current layer and department
  const currentLayerSessions = useMemo(() => {
    return sessions.filter(s => {
      const sLayer = s.layer || CHAT_LAYERS.CURATED;
      if (activeLayer === CHAT_LAYERS.CURATED) {
        return sLayer === CHAT_LAYERS.CURATED;
      }
      const isSchema = sLayer === CHAT_LAYERS.SCHEMA || (typeof sLayer === 'string' && sLayer.startsWith('schema'));
      if (!isSchema) return false;
      const sDept = s.department || (isSchema ? DEFAULT_DEPARTMENT : null);
      if (sDept === activeDepartment) return true;
      const sDepts = String(sDept).split(',').map(d => d.trim());
      return sDepts.some(d => activeDepartments.includes(d));
    });
  }, [sessions, activeLayer, activeDepartment, activeDepartments]);

  // 2. Initialize WebSocket Connection and Listen to Connection Status
  useEffect(() => {
    chatWebSocketService.connect();
    const unsub = chatWebSocketService.onStatusChange((status) => {
      setConnectionStatus(status);
    });
    return () => unsub();
  }, []);

  // Dynamic SDUI Synchronization with Backend
  const syncSduiSettings = useCallback(async (customUsername = null) => {
    try {
      const serverSdui = await chatbotApi.getSduiSettings(customUsername);
      if (serverSdui && typeof serverSdui === 'object') {
        if (serverSdui.cfmsId || serverSdui.cfms_id) {
          const newUid = String(serverSdui.cfmsId || serverSdui.cfms_id).trim();
          setUsernameState(newUid);
          chatStorage.setStoredUsername(newUid);
        }
        if (serverSdui.name || serverSdui.display_name) {
          const newName = String(serverSdui.name || serverSdui.display_name).trim();
          setUserDisplayNameState(newName);
          chatStorage.setStoredDisplayName(newName);
        }
        setSduiPrivilegesState(prev => {
          const merged = { ...prev, ...serverSdui };
          chatStorage.saveSduiPrivileges(merged);

          // Schema Layer Enforcement
          if (merged.isSchemaEnabled !== undefined) {
            const schemaOn = Boolean(merged.isSchemaEnabled);
            setIsSchemaEnabledState(schemaOn);
            chatStorage.saveIsSchemaEnabled(schemaOn);
            if (!schemaOn) {
              setActiveLayerState(curr => {
                if (curr === CHAT_LAYERS.SCHEMA) {
                  chatStorage.saveActiveLayer(CHAT_LAYERS.CURATED);
                  return CHAT_LAYERS.CURATED;
                }
                return curr;
              });
            }
          }

          // About Section Enforcement
          if (merged.showAboutSection === false) {
            setActiveRightView(curr => (curr === 'about' ? 'chat' : curr));
          }

          // Account Suspension Warning
          if (merged.is_active === false) {
            showSecurityToast('🔒 Account suspended by administrator. Access restricted.');
          }

          if (!isDevToolsRestricted(merged)) {
            setIsDevToolsOpen(false);
            setIsSecurityViolationActive(false);
          }

          return merged;
        });
        return serverSdui;
      }
    } catch (err) {
      console.warn('SDUI synchronization failed:', err);
    }
    return null;
  }, [showSecurityToast]);

  // 3. Fetch SDUI Settings & Privileges on Chat Init & Storage Listeners
  useEffect(() => {
    syncSduiSettings();

    const handleStorageChange = (e) => {
      if (e.key === 'username' || e.key === 'userInfo' || e.key === 'token') {
        syncSduiSettings();
      }
    };

    window.addEventListener('storage', handleStorageChange);
    return () => {
      window.removeEventListener('storage', handleStorageChange);
    };
  }, [syncSduiSettings]);

  // 4. Fetch Sessions & History from Backend on Mount / Layer / Department Switch
  useEffect(() => {
    let isMounted = true;

    const syncWithBackend = async () => {
      try {
        const isSchema = activeLayer === CHAT_LAYERS.SCHEMA;
        const deptForSync = isSchema ? activeDepartment : null;
        const deptFilterList = isSchema ? activeDepartments : null;
        const backendSessions = await chatbotApi.getChatSessions(activeLayer, deptForSync);

        if (!isMounted) return;

        if (Array.isArray(backendSessions) && backendSessions.length > 0) {
          setSessions(prev => _mergeSessionsFromBackend(prev, backendSessions, activeLayer, deptFilterList, activeRequestsRef.current));

          const targetId = (activeSessionId && backendSessions.some(s => s.id === activeSessionId))
            ? activeSessionId
            : backendSessions[0]?.id;

          if (targetId) {
            setActiveSessionId(targetId);

            // Fetch initial message page for the active session (turn-paginated)
            const chatLimit = Number(sduiPrivileges?.chatHistoryPageLimit || sduiPrivileges?.chatPageLimit || 10);
            const sessionDetails = await chatbotApi.getSessionHistory(targetId, activeLayer, deptForSync, { limit: chatLimit });
            if (isMounted && sessionDetails && Array.isArray(sessionDetails.messages) && sessionDetails.messages.length > 0) {
              setSessions(prev =>
                prev.map(s => (s.id === targetId ? {
                  ...s,
                  department: sessionDetails.department ?? s.department,
                  messages: sessionDetails.messages,
                } : s))
              );
              if (sessionDetails.pagination) {
                setSessionPagination(prev => ({
                  ...prev,
                  [targetId]: {
                    hasMore: sessionDetails.pagination.has_more ?? false,
                    nextBeforeId: sessionDetails.pagination.next_before_id ?? null,
                    totalTurns: sessionDetails.pagination.total_turns ?? 0,
                    isLoadingOlder: false,
                  }
                }));
              }
              const hasPending = sessionDetails.messages.some(
                m => m.role === 'assistant' && (m.status === 'processing' || m.status === 'queued')
              );
              if (hasPending) {
                setLoadingSessions(prev => ({ ...prev, [targetId]: true }));
                setSessionProgress(prev => ({
                  ...prev,
                  [targetId]: { step: 'processing', message: 'Analyzing query and synthesizing response...' }
                }));
              }
            }
          }
        } else {
          // Ensure at least one local session exists for current layer + department
          setSessions(prev => {
            const hasMatching = prev.some(s => {
              const sLayer = s.layer || CHAT_LAYERS.CURATED;
              if (sLayer !== activeLayer) return false;
              if (!isSchema) return true;
              const sDepts = String(s.department || DEFAULT_DEPARTMENT).split(',').map(d => d.trim());
              return sDepts.some(d => activeDepartments.includes(d));
            });
            if (hasMatching) return prev;
            const defaultSession = createSessionObject([], activeLayer, isSchema ? activeDepartment : 'curated');
            setActiveSessionId(defaultSession.id);
            return [defaultSession, ...prev];
          });
        }
      } catch (err) {
        console.warn('Backend sync failed, continuing with cached session state:', err);
      }
    };

    syncWithBackend();

    return () => {
      isMounted = false;
    };
  }, [activeLayer, activeDepartment, createSessionObject]);

  // 5. Copy Protection & DevTools Heuristic Detection
  useEffect(() => {
    const isCopyProtected = Boolean(sduiPrivileges?.copyProtection);

    if (!isCopyProtected && !isDevToolsProtected) {
      setIsDevToolsOpen(false);
      setIsSecurityViolationActive(false);
      return;
    }

    const handleCopy = (e) => {
      if (!isCopyProtected) return;
      const isInsideChat = e.target?.closest?.('.cb-root') || document.activeElement?.closest?.('.cb-root');
      if (isInsideChat) {
        e.preventDefault();
        if (e.clipboardData) {
          e.clipboardData.setData('text/plain', '');
        }
        showSecurityToast('🔒 Content copy protection is enabled by administrator.');
      }
    };

    const handleCut = (e) => {
      if (!isCopyProtected) return;
      if (e.target?.closest?.('.cb-root')) {
        e.preventDefault();
        showSecurityToast('🔒 Content modification is restricted.');
      }
    };

    const handleContextMenu = (e) => {
      if (!isCopyProtected) return;
      if (e.target?.closest?.('.cb-root')) {
        e.preventDefault();
        showSecurityToast('🔒 Right-click context menu is restricted on protected content.');
      }
    };

    const handleKeyDown = (e) => {
      if (!isCopyProtected && !isDevToolsProtected) return;
      const isInsideChat = e.target?.closest?.('.cb-root');

      // Intercept Ctrl+C / Cmd+C inside chat
      if (isCopyProtected && (e.ctrlKey || e.metaKey) && (e.key === 'c' || e.key === 'C')) {
        if (isInsideChat) {
          e.preventDefault();
          showSecurityToast('🔒 Clipboard copy shortcut is disabled by policy.');
          return;
        }
      }

      // Intercept Ctrl+U (View Source)
      if ((e.ctrlKey || e.metaKey) && (e.key === 'u' || e.key === 'U')) {
        if (isInsideChat || isDevToolsProtected) {
          if (isDevToolsProtected) {
            e.preventDefault();
            setIsSecurityViolationActive(true);
            showSecurityToast('🔒 Security Notice: View Source shortcut blocked. Chat has been disabled from UI.');
          } else if (isInsideChat) {
            showSecurityToast('🔒 Source viewing is restricted.');
          }
          return;
        }
      }

      // Intercept DevTools shortcuts (F12, Ctrl+Shift+I/J/C, Cmd+Opt+I/J/C) only if DevTools is protected
      if (isDevToolsProtected) {
        const isF12 = e.key === 'F12';
        const isInspectShortcut = (e.ctrlKey || e.metaKey) && e.shiftKey && ['I', 'i', 'J', 'j', 'C', 'c'].includes(e.key);
        if (isF12 || isInspectShortcut) {
          e.preventDefault();
          setIsSecurityViolationActive(true);
          showSecurityToast('⚠️ Security Violation: Developer inspection tools restricted. Chat option has been disabled from UI.');
          return;
        }

        if (e.key === 'PrintScreen') {
          showSecurityToast('⚠️ Screenshot detection: protected data.');
        }
      }
    };

    // DevTools detection heuristic
    const checkDevTools = () => {
      if (!isDevToolsProtected) {
        setIsDevToolsOpen(false);
        setIsSecurityViolationActive(false);
        return;
      }
      const threshold = 160;
      const widthThreshold = window.outerWidth - window.innerWidth > threshold;
      const heightThreshold = window.outerHeight - window.innerHeight > threshold;
      const detected = widthThreshold || heightThreshold;
      setIsDevToolsOpen(detected);
      if (detected) {
        setIsSecurityViolationActive(true);
        showSecurityToast('⚠️ Security Notice: DevTools inspection active. Chat option has been disabled from UI.');
      } else {
        setIsSecurityViolationActive(false);
      }
    };

    window.addEventListener('copy', handleCopy, true);
    window.addEventListener('cut', handleCut, true);
    window.addEventListener('contextmenu', handleContextMenu, true);
    window.addEventListener('keydown', handleKeyDown, true);
    window.addEventListener('resize', checkDevTools);

    let intervalId = null;
    if (isDevToolsProtected) {
      intervalId = setInterval(checkDevTools, 2500);
    }

    return () => {
      window.removeEventListener('copy', handleCopy, true);
      window.removeEventListener('cut', handleCut, true);
      window.removeEventListener('contextmenu', handleContextMenu, true);
      window.removeEventListener('keydown', handleKeyDown, true);
      window.removeEventListener('resize', checkDevTools);
      if (intervalId) clearInterval(intervalId);
    };
  }, [sduiPrivileges?.copyProtection, isDevToolsProtected, showSecurityToast]);

  // 6. Persist State Changes to localStorage
  useEffect(() => {
    chatStorage.saveViewMode(viewMode);
  }, [viewMode]);

  useEffect(() => {
    chatStorage.saveActiveLayer(activeLayer);
  }, [activeLayer]);

  // Initial mount grace period to avoid processing stale popstate events on page reload
  useEffect(() => {
    const timer = setTimeout(() => {
      isInitialMountRef.current = false;
    }, 800);
    return () => clearTimeout(timer);
  }, []);

  // Fullscreen mode browser history handling (preserves fullscreen maximized state across reloads)
  useEffect(() => {
    if (viewMode === VIEW_MODES.FULLSCREEN) {
      if (!window.history.state?.cbFullscreen) {
        window.history.pushState({ cbFullscreen: true }, '');
        fullscreenHistoryPushedRef.current = true;
      }

      const handlePopState = (e) => {
        // Critical: Do NOT minimize if popstate fired during initial reload
        if (isInitialMountRef.current) return;

        // If user pressed browser Back button out of fullscreen state
        if (!e.state?.cbFullscreen) {
          fullscreenHistoryPushedRef.current = false;
          setViewMode(VIEW_MODES.MINI);
        }
      };

      window.addEventListener('popstate', handlePopState);

      return () => {
        window.removeEventListener('popstate', handlePopState);
        // CRITICAL: DO NOT call window.history.back() here in cleanup!
        // Calling window.history.back() during cleanup triggers popstate on StrictMode remount
        // and browser reloads, which would minimize fullscreen back to mini!
      };
    } else {
      if (fullscreenHistoryPushedRef.current && window.history.state?.cbFullscreen) {
        fullscreenHistoryPushedRef.current = false;
        try {
          window.history.back();
        } catch {}
      }
    }
  }, [viewMode]);

  useEffect(() => {
    chatStorage.saveSessions(sessions);
  }, [sessions]);

  useEffect(() => {
    chatStorage.saveActiveSessionId(activeSessionId, activeLayer);
  }, [activeSessionId, activeLayer]);

  useEffect(() => {
    chatStorage.saveUnreadCount(unreadCount);
  }, [unreadCount]);

  useEffect(() => {
    localStorage.setItem(
      'chatbot_suggestions_disabled',
      String(suggestionsDisabled)
    );
  }, [suggestionsDisabled]);

  // Derived active session & messages
  const activeSession = useMemo(() => {
    if (activeLayer === CHAT_LAYERS.SCHEMA) {
      const inLayerAndDept = sessions.find(s => {
        if (s.id !== activeSessionId) return false;
        const sLayer = s.layer || CHAT_LAYERS.CURATED;
        const isSchema = sLayer === CHAT_LAYERS.SCHEMA || (typeof sLayer === 'string' && sLayer.startsWith('schema'));
        if (!isSchema) return false;
        const sDept = s.department || (isSchema ? DEFAULT_DEPARTMENT : null);
        if (sDept === activeDepartment) return true;
        const sDepts = String(sDept).split(',').map(d => d.trim());
        return sDepts.some(d => activeDepartments.includes(d));
      });
      if (inLayerAndDept) return inLayerAndDept;

      const fallbackDept = sessions.find(s => {
        const sLayer = s.layer || CHAT_LAYERS.CURATED;
        const isSchema = sLayer === CHAT_LAYERS.SCHEMA || (typeof sLayer === 'string' && sLayer.startsWith('schema'));
        if (!isSchema) return false;
        const sDept = s.department || (isSchema ? DEFAULT_DEPARTMENT : null);
        if (sDept === activeDepartment) return true;
        const sDepts = String(sDept).split(',').map(d => d.trim());
        return sDepts.some(d => activeDepartments.includes(d));
      });
      if (fallbackDept) return fallbackDept;
    }

    const inLayer = sessions.find(s => s.id === activeSessionId && (s.layer || CHAT_LAYERS.CURATED) === activeLayer);
    if (inLayer) return inLayer;
    const fallbackInLayer = sessions.find(s => (s.layer || CHAT_LAYERS.CURATED) === activeLayer);
    return fallbackInLayer || sessions[0] || null;
  }, [sessions, activeSessionId, activeLayer, activeDepartment, activeDepartments]);

  const messages = useMemo(() => {
    return activeSession ? (activeSession.messages || []) : [];
  }, [activeSession]);

  // Layer Switcher Handler
  const setActiveLayer = useCallback(async (newLayer) => {
    if (newLayer !== CHAT_LAYERS.SCHEMA && newLayer !== CHAT_LAYERS.CURATED) {
      newLayer = DEFAULT_LAYER;
    }

    if (newLayer === activeLayer) return;

    setActiveLayerState(newLayer);
    chatStorage.saveActiveLayer(newLayer);
    setActiveRightView('chat');

    // Check for existing session in target layer
    const matchingSessions = sessions.filter(s => {
      const sLayer = s.layer || CHAT_LAYERS.CURATED;
      if (newLayer === CHAT_LAYERS.SCHEMA) {
        const isSchema = sLayer === CHAT_LAYERS.SCHEMA || (typeof sLayer === 'string' && sLayer.startsWith('schema'));
        if (!isSchema) return false;
        const sDept = s.department || (isSchema ? DEFAULT_DEPARTMENT : null);
        if (sDept === activeDepartment) return true;
        const sDepts = String(sDept).split(',').map(d => d.trim());
        return sDepts.some(d => activeDepartments.includes(d));
      }
      return sLayer === newLayer;
    });
    const savedLayerSessionId = chatStorage.getActiveSessionId(newLayer);

    let targetSession = null;
    if (savedLayerSessionId && matchingSessions.some(s => s.id === savedLayerSessionId)) {
      targetSession = matchingSessions.find(s => s.id === savedLayerSessionId);
    } else if (matchingSessions.length > 0) {
      targetSession = matchingSessions[0];
    }

    const targetDeptForLayer = newLayer === CHAT_LAYERS.SCHEMA ? activeDepartment : null;

    if (targetSession) {
      setActiveSessionId(targetSession.id);
      chatStorage.saveActiveSessionId(targetSession.id, newLayer);

      // If messages not loaded, load session history
      if (!targetSession.messages || targetSession.messages.length <= 1) {
        try {
          const details = await chatbotApi.getSessionHistory(targetSession.id, newLayer, targetDeptForLayer);
          if (details && Array.isArray(details.messages) && details.messages.length > 0) {
            setSessions(prev => prev.map(s => (s.id === targetSession.id ? { ...s, department: details.department ?? s.department, messages: details.messages } : s)));
          }
        } catch (e) {
          // ignore
        }
      }
    } else {
      // Create fresh session for this layer
      const fresh = createSessionObject([], newLayer, newLayer === CHAT_LAYERS.SCHEMA ? activeDepartment : 'curated');
      setSessions(prev => [fresh, ...prev]);
      setActiveSessionId(fresh.id);
      chatStorage.saveActiveSessionId(fresh.id, newLayer);
    }

    // Attempt background sync for this layer from backend without wiping loaded messages
    try {
      const backendHistory = await chatbotApi.getChatSessions(newLayer, targetDeptForLayer);
      if (Array.isArray(backendHistory) && backendHistory.length > 0) {
        const deptFilterList = newLayer === CHAT_LAYERS.SCHEMA ? activeDepartments : null;
        setSessions(prev => _mergeSessionsFromBackend(prev, backendHistory, newLayer, deptFilterList, activeRequestsRef.current));
        if (!targetSession || (!targetSession.messages || targetSession.messages.length <= 1)) {
          const firstBackend = backendHistory[0];
          if (firstBackend?.id) {
            setActiveSessionId(firstBackend.id);
            chatStorage.saveActiveSessionId(firstBackend.id, newLayer);
            const details = await chatbotApi.getSessionHistory(firstBackend.id, newLayer, targetDeptForLayer);
            if (details && Array.isArray(details.messages) && details.messages.length > 0) {
              setSessions(prev => prev.map(s => (s.id === firstBackend.id ? { ...s, department: details.department ?? s.department, messages: details.messages } : s)));
            }
          }
        }
      }
    } catch (err) {
      console.warn(`Failed to fetch chat history for layer ${newLayer}:`, err);
    }
  }, [activeLayer, activeDepartment, activeDepartments, sessions, createSessionObject]);

  // Multi-Department Handlers
  const setActiveDepartment = useCallback((val) => {
    let nextList = [];
    if (Array.isArray(val)) {
      nextList = val.map(s => String(s).trim()).filter(Boolean);
    } else if (typeof val === 'string') {
      nextList = val.split(',').map(s => s.trim()).filter(Boolean);
    }
    if (nextList.length === 0) {
      nextList = [DEFAULT_DEPARTMENT];
    }
    setActiveDepartmentsState(nextList);
    const joined = nextList.join(',');
    chatStorage.saveActiveDepartment(joined);

    // Switch active session to matching department if in schema mode
    if (activeLayer === CHAT_LAYERS.SCHEMA) {
      const matchingDeptSessions = sessions.filter(s => {
        const sLayer = s.layer || CHAT_LAYERS.CURATED;
        const isSchema = sLayer === CHAT_LAYERS.SCHEMA || (typeof sLayer === 'string' && sLayer.startsWith('schema'));
        if (!isSchema) return false;
        const sDept = s.department || (isSchema ? DEFAULT_DEPARTMENT : null);
        if (sDept === joined) return true;
        const sDepts = String(sDept).split(',').map(d => d.trim());
        return sDepts.some(d => nextList.includes(d));
      });

      if (matchingDeptSessions.length > 0) {
        const picked = matchingDeptSessions[0];
        setActiveSessionId(picked.id);
        chatStorage.saveActiveSessionId(picked.id, activeLayer);
        if (!picked.messages || picked.messages.length <= 1) {
          const chatLimit = Number(sduiPrivileges?.chatHistoryPageLimit || sduiPrivileges?.chatPageLimit || 10);
          chatbotApi.getSessionHistory(picked.id, activeLayer, joined, { limit: chatLimit })
            .then(details => {
              if (details && Array.isArray(details.messages) && details.messages.length > 0) {
                setSessions(prev => prev.map(s => (s.id === picked.id ? { ...s, department: details.department ?? s.department, messages: details.messages } : s)));
              }
            })
            .catch(() => {});
        }
      } else {
        const fresh = createSessionObject([], activeLayer, joined);
        setSessions(prev => [fresh, ...prev]);
        setActiveSessionId(fresh.id);
        chatStorage.saveActiveSessionId(fresh.id, activeLayer);
      }
    }
  }, [activeLayer, sessions, createSessionObject, sduiPrivileges]);

  const toggleDepartment = useCallback((deptId) => {
    if (!deptId) return;
    setActiveDepartmentsState(prev => {
      const exists = prev.includes(deptId);
      let updated;
      if (exists) {
        if (prev.length <= 1) {
          showSecurityToast('At least one department must remain selected.');
          return prev;
        }
        updated = prev.filter(d => d !== deptId);
      } else {
        updated = [...prev, deptId];
      }
      const joined = updated.join(',');
      chatStorage.saveActiveDepartment(joined);
      if (activeLayer === CHAT_LAYERS.SCHEMA && activeSessionId) {
        setSessions(prevSessions =>
          prevSessions.map(s => (s.id === activeSessionId ? { ...s, department: joined } : s))
        );
      }
      return updated;
    });
  }, [showSecurityToast, activeLayer, activeSessionId]);

  const selectAllDepartments = useCallback(() => {
    const allIds = SCHEMA_DEPARTMENTS.map(d => d.id);
    const joined = allIds.join(',');
    setActiveDepartmentsState(allIds);
    chatStorage.saveActiveDepartment(joined);
    if (activeLayer === CHAT_LAYERS.SCHEMA && activeSessionId) {
      setSessions(prevSessions =>
        prevSessions.map(s => (s.id === activeSessionId ? { ...s, department: joined } : s))
      );
    }
  }, [activeLayer, activeSessionId]);

  const selectSingleDepartment = useCallback((deptId) => {
    if (!deptId) return;
    setActiveDepartment(deptId);
  }, [setActiveDepartment]);

  // SDUI Visibility Controller
  const setIsSchemaEnabled = useCallback((enabled) => {
    const val = Boolean(enabled);
    setIsSchemaEnabledState(val);
    chatStorage.saveIsSchemaEnabled(val);
    setSduiPrivilegesState(prev => {
      const next = { ...prev, isSchemaEnabled: val };
      chatStorage.saveSduiPrivileges(next);
      return next;
    });
    if (!val && activeLayer === CHAT_LAYERS.SCHEMA) {
      setActiveLayer(CHAT_LAYERS.CURATED);
    }
  }, [activeLayer, setActiveLayer]);

  // Layout switcher
  const setSuggestionLayout = useCallback((layout) => {
    const valid =
      layout === SUGGESTION_LAYOUTS.VERTICAL
        ? SUGGESTION_LAYOUTS.VERTICAL
        : SUGGESTION_LAYOUTS.HORIZONTAL;

    setSuggestionLayoutState(valid);
    setSuggestionsDisabledState(false);
    suggestionsService.setSuggestionsDisabled(false);
    chatStorage.saveSuggestionLayout(valid);
  }, []);

  const setSuggestionsDisabled = useCallback((disabled) => {
    const val = Boolean(disabled);
    setSuggestionsDisabledState(val);
    suggestionsService.setSuggestionsDisabled(val);
  }, []);

  // UI State Control Handlers
  const openChat = useCallback((mode = VIEW_MODES.MINI) => {
    if (canAccessChatbot === false) {
      showSecurityToast('🔒 Chatbot access privilege is not granted for your role.');
      return;
    }
    if (isChatDisabledBySecurity) {
      showSecurityToast('🔒 Chat option is disabled due to DevTools security violation.');
      return;
    }
    setViewMode(mode);
    setUnreadCount(0);
  }, [canAccessChatbot, isChatDisabledBySecurity, showSecurityToast]);

  const closeChat = useCallback(() => {
    setViewMode(VIEW_MODES.CLOSED);
  }, []);

  const toggleFullscreen = useCallback(() => {
    if (canAccessChatbot === false) {
      showSecurityToast('🔒 Chatbot access privilege is not granted for your role.');
      return;
    }
    if (isChatDisabledBySecurity) {
      showSecurityToast('🔒 Chat option is disabled due to DevTools security violation.');
      return;
    }
    setViewMode(prev => (prev === VIEW_MODES.FULLSCREEN ? VIEW_MODES.MINI : VIEW_MODES.FULLSCREEN));
    setUnreadCount(0);
  }, [canAccessChatbot, isChatDisabledBySecurity, showSecurityToast]);

  const markAsRead = useCallback(() => {
    setUnreadCount(0);
  }, []);

  // Schema & About View Handlers
  const openAboutView = useCallback((groupName = null) => {
    setActiveRightView('about');
    if (groupName !== undefined && groupName !== null) {
      setSelectedSchemaGroup(groupName);
    }
  }, []);

  const closeAboutView = useCallback(() => {
    setActiveRightView('chat');
  }, []);

  // Session Handlers
  const createNewSession = useCallback((layerOverride, departmentOverride) => {
    const targetLayer = layerOverride || activeLayer;
    const targetDept = departmentOverride || (targetLayer === CHAT_LAYERS.SCHEMA ? activeDepartment : 'curated');
    const newSession = createSessionObject([], targetLayer, targetDept);
    setSessions(prev => [newSession, ...prev]);
    setActiveSessionId(newSession.id);
    chatStorage.saveActiveSessionId(newSession.id, targetLayer);
    setActiveRightView('chat');
    return newSession.id;
  }, [activeLayer, activeDepartment, createSessionObject]);

  const loadSession = useCallback(async (sessionId) => {
    if (!sessionId) return;
    setActiveSessionId(sessionId);
    setActiveRightView('chat');

    const current = sessions.find(s => s.id === sessionId);
    const sessionLayer = current?.layer || activeLayer;
    const sessionDept = (sessionLayer === CHAT_LAYERS.SCHEMA) ? (current?.department || activeDepartment) : null;
    chatStorage.saveActiveSessionId(sessionId, sessionLayer);

    const chatLimit = Number(sduiPrivileges?.chatHistoryPageLimit || sduiPrivileges?.chatPageLimit || 10);

    // If messages are not yet loaded for this session, fetch from backend (turn-paginated)
    if (!current || !current.messages || current.messages.length <= 1) {
      try {
        const sessionDetails = await chatbotApi.getSessionHistory(sessionId, sessionLayer, sessionDept, { limit: chatLimit });
        if (sessionDetails && Array.isArray(sessionDetails.messages) && sessionDetails.messages.length > 0) {
          setSessions(prev =>
            prev.map(s => (s.id === sessionId ? { ...s, messages: sessionDetails.messages } : s))
          );
          if (sessionDetails.pagination) {
            setSessionPagination(prev => ({
              ...prev,
              [sessionId]: {
                hasMore: sessionDetails.pagination.has_more ?? false,
                nextBeforeId: sessionDetails.pagination.next_before_id ?? null,
                totalTurns: sessionDetails.pagination.total_turns ?? 0,
                isLoadingOlder: false,
              }
            }));
          }
          const hasPending = sessionDetails.messages.some(
            m => m.role === 'assistant' && (m.status === 'processing' || m.status === 'queued')
          );
          if (hasPending) {
            setLoadingSessions(prev => ({ ...prev, [sessionId]: true }));
            setSessionProgress(prev => ({
              ...prev,
              [sessionId]: { step: 'processing', message: 'Analyzing query and synthesizing response...' }
            }));
          }
        }
      } catch (err) {
        console.warn('Failed to load session messages from backend:', err);
      }
    }
  }, [sessions, activeLayer, activeDepartment, sduiPrivileges]);

  const loadOlderMessages = useCallback(async (targetSessionId) => {
    const sessionId = targetSessionId || activeSessionId;
    if (!sessionId) return;

    const currentPag = sessionPagination[sessionId];
    if (currentPag?.isLoadingOlder || currentPag?.hasMore === false) {
      return;
    }

    const currentSession = sessions.find(s => s.id === sessionId);
    const sessionLayer = currentSession?.layer || activeLayer;
    const sessionDept = (sessionLayer === CHAT_LAYERS.SCHEMA)
      ? (currentSession?.department || activeDepartment || DEFAULT_DEPARTMENT)
      : null;

    const chatLimit = Number(sduiPrivileges?.chatHistoryPageLimit || sduiPrivileges?.chatPageLimit || 10);
    const beforeId = currentPag?.nextBeforeId || currentSession?.messages?.[0]?.id;

    setSessionPagination(prev => ({
      ...prev,
      [sessionId]: {
        ...(prev[sessionId] || {}),
        isLoadingOlder: true,
      }
    }));

    try {
      const olderDetails = await chatbotApi.getSessionHistory(
        sessionId,
        sessionLayer,
        sessionDept,
        {
          limit: chatLimit,
          before_id: beforeId,
        }
      );

      if (olderDetails && Array.isArray(olderDetails.messages) && olderDetails.messages.length > 0) {
        setSessions(prev => prev.map(s => {
          if (s.id !== sessionId) return s;
          const existingIds = new Set((s.messages || []).map(m => m.id));
          const newOlder = olderDetails.messages.filter(m => !existingIds.has(m.id));
          return {
            ...s,
            messages: [...newOlder, ...(s.messages || [])],
          };
        }));
      }

      setSessionPagination(prev => ({
        ...prev,
        [sessionId]: {
          hasMore: olderDetails?.pagination?.has_more ?? false,
          nextBeforeId: olderDetails?.pagination?.next_before_id ?? null,
          totalTurns: olderDetails?.pagination?.total_turns ?? (prev[sessionId]?.totalTurns || 0),
          isLoadingOlder: false,
        }
      }));
    } catch (err) {
      console.warn('Failed to load older messages for session:', err);
      setSessionPagination(prev => ({
        ...prev,
        [sessionId]: {
          ...(prev[sessionId] || {}),
          isLoadingOlder: false,
        }
      }));
    }
  }, [activeSessionId, sessionPagination, sessions, activeLayer, activeDepartment, sduiPrivileges]);

  const cancelCurrentRequest = useCallback(async (sessionIdToCancel) => {
    const targetId = sessionIdToCancel || activeSessionId;
    if (!targetId) return;

    const sessionReq = activeRequestsRef.current[targetId];
    if (sessionReq) {
      if (sessionReq.controller) {
        sessionReq.controller.abort();
      }
      if (sessionReq.requestId) {
        try {
          await chatbotApi.cancelChatRequest({ requestId: sessionReq.requestId });
        } catch (err) {
          console.warn('Failed to send cancel signal:', err);
        }
      }
      delete activeRequestsRef.current[targetId];
    }

    setLoadingSessions(prev => {
      const next = { ...prev };
      delete next[targetId];
      return next;
    });
    setSessionProgress(prev => {
      const next = { ...prev };
      delete next[targetId];
      return next;
    });
  }, [activeSessionId]);

  const deleteSession = useCallback(async (sessionId) => {
    // If target session has an in-flight request, cancel it first
    if (activeRequestsRef.current[sessionId]) {
      cancelCurrentRequest(sessionId);
    }

    const sessionToDelete = sessions.find(s => s.id === sessionId);
    const sessionLayer = sessionToDelete?.layer || activeLayer;

    // 1. Optimistic local update
    setSessions(prev => {
      const filtered = prev.filter(s => s.id !== sessionId);
      const remainingInLayer = filtered.filter(s => (s.layer || CHAT_LAYERS.CURATED) === sessionLayer);

      if (remainingInLayer.length === 0) {
        const fresh = createSessionObject([], sessionLayer);
        if (activeSessionId === sessionId) {
          setActiveSessionId(fresh.id);
          chatStorage.saveActiveSessionId(fresh.id, sessionLayer);
        }
        return [fresh, ...filtered];
      }

      if (activeSessionId === sessionId) {
        setActiveSessionId(remainingInLayer[0].id);
        chatStorage.saveActiveSessionId(remainingInLayer[0].id, sessionLayer);
      }
      return filtered;
    });

    // 2. Call backend delete action
    const sessionDept = sessionToDelete?.department || (sessionLayer === CHAT_LAYERS.SCHEMA ? activeDepartment : null);
    try {
      await chatbotApi.deleteChatSession(sessionId, sessionLayer, sessionDept);
    } catch (err) {
      console.warn('Backend deleteSession warning:', err);
    }
  }, [activeSessionId, activeLayer, activeDepartment, cancelCurrentRequest, sessions, createSessionObject]);

  const clearChat = useCallback(async () => {
    if (!activeSessionId) return;

    const currentSession = sessions.find(s => s.id === activeSessionId);
    const sessionLayer = currentSession?.layer || activeLayer;
    const isSchema = sessionLayer === CHAT_LAYERS.SCHEMA;
    const sessionDept = currentSession?.department || (isSchema ? activeDepartment : 'curated');
    const defaultWelcome = isSchema ? INITIAL_SCHEMA_WELCOME_MESSAGE : INITIAL_WELCOME_MESSAGE;

    // Reset messages in local active session
    setSessions(prev => prev.map(session => {
      if (session.id === activeSessionId) {
        return {
          ...session,
          updatedAt: new Date().toISOString(),
          messages: [{ ...defaultWelcome, id: `welcome_${Date.now()}`, sessionId: session.id, layer: sessionLayer, department: sessionDept }],
        };
      }
      return session;
    }));

    // Notify backend
    try {
      await chatbotApi.deleteChatSession(activeSessionId, sessionLayer, sessionDept);
    } catch (err) {
      console.warn('Backend clearChat warning:', err);
    }
  }, [activeSessionId, activeLayer, activeDepartment, sessions]);

  const clearAllSessions = useCallback(async (layerOverride) => {
    const targetLayer = layerOverride || activeLayer;
    const targetDept = targetLayer === CHAT_LAYERS.SCHEMA ? activeDepartment : null;

    // Cancel all in-flight queries across all sessions
    Object.keys(activeRequestsRef.current).forEach(sId => {
      cancelCurrentRequest(sId);
    });

    const fresh = createSessionObject([], targetLayer, targetDept || 'curated');
    setSessions(prev => {
      const otherLayers = prev.filter(s => (s.layer || CHAT_LAYERS.CURATED) !== targetLayer);
      return [fresh, ...otherLayers];
    });
    setActiveSessionId(fresh.id);
    chatStorage.saveActiveSessionId(fresh.id, targetLayer);

    try {
      await chatbotApi.clearAllHistory(targetLayer, targetDept);
    } catch (err) {
      console.warn('Backend clearAllHistory warning:', err);
    }
  }, [activeLayer, activeDepartment, cancelCurrentRequest, createSessionObject]);

  // Core Send Message Handler
  const sendMessage = useCallback(async (content, targetSessionIdOverride, layerOverride) => {
    const trimmed = content?.trim();
    if (!trimmed) return;

    let targetSessionId = targetSessionIdOverride || activeSessionId;
    const targetSession = sessions.find(s => s.id === targetSessionId);
    const targetLayer = layerOverride || targetSession?.layer || activeLayer;
    const targetDept = (targetLayer === CHAT_LAYERS.SCHEMA)
      ? (activeDepartment || targetSession?.department || DEFAULT_DEPARTMENT)
      : 'curated';

    // Ensure we have an active session
    if (!targetSessionId || !sessions.some(s => s.id === targetSessionId)) {
      targetSessionId = createNewSession(targetLayer, targetDept);
    }

    // Check user active status from SDUI RBAC
    if (sduiPrivileges?.is_active === false) {
      showSecurityToast('🔒 Account suspended by administrator. Access restricted.');
      return;
    }

    // Check Chatbot access privilege (block even if authToken is verified)
    if (canAccessChatbot === false) {
      showSecurityToast('🔒 Chatbot access privilege is not granted. Query cannot be processed.');
      return;
    }

    // Check DevTools security lockout
    if (isChatDisabledBySecurity) {
      showSecurityToast('🔒 Chat option is disabled due to DevTools security violation.');
      return;
    }

    // Check schema layer permission from SDUI RBAC
    if (targetLayer === CHAT_LAYERS.SCHEMA && sduiPrivileges?.isSchemaEnabled === false) {
      showSecurityToast('🔒 Schema layer querying is restricted for your role.');
      return;
    }

    // Prevent duplicate concurrent requests in the same session
    if (loadingSessions[targetSessionId]) {
      return;
    }

    const now = new Date().toISOString();
    const userMsg = {
      id: `msg_user_${Date.now()}`,
      role: ROLES.USER,
      content: trimmed,
      timestamp: now,
      sessionId: targetSessionId,
      layer: targetLayer,
      department: targetDept,
    };

    // 1. Instantly append user message to target session in local state
    setSessions(prev => prev.map(session => {
      if (session.id === targetSessionId) {
        const isFirstUserMsg = (session.messages || []).filter(m => m.role === ROLES.USER).length === 0;
        const newTitle = isFirstUserMsg
          ? trimmed.slice(0, 30) + (trimmed.length > 30 ? '...' : '')
          : session.title;

        return {
          ...session,
          title: newTitle,
          layer: targetLayer,
          department: targetDept,
          updatedAt: now,
          messages: [...(session.messages || []), userMsg],
        };
      }
      return session;
    }));

    // Set loading & initial progress specifically for targetSessionId
    setLoadingSessions(prev => ({ ...prev, [targetSessionId]: true }));
    setSessionProgress(prev => ({
      ...prev,
      [targetSessionId]: {
        step: 'queued',
        message: targetLayer === CHAT_LAYERS.SCHEMA ? 'Inspecting schema model & analyzing request...' : 'Submitting query to assistant...',
        timestamp: new Date().toISOString(),
      },
    }));

    const requestId = `req_${Date.now()}_${Math.random().toString(36).substr(2, 6)}`;
    const controller = new AbortController();
    activeRequestsRef.current[targetSessionId] = { requestId, controller };

    try {
      // 2. Call backend via WebSocket or HTTP fallback with progress streaming
      const assistantMsg = await chatbotApi.sendChatMessage({
        question: trimmed,
        sessionId: targetSessionId,
        requestId: requestId,
        signal: controller.signal,
        layer: targetLayer,
        department: targetDept,
        onProgress: (prog) => {
          setSessionProgress(prev => ({
            ...prev,
            [targetSessionId]: prog,
          }));
        },
      });

      // 3. Append assistant response to target session
      setSessions(prev => prev.map(session => {
        if (session.id === targetSessionId) {
          return {
            ...session,
            updatedAt: new Date().toISOString(),
            messages: [...(session.messages || []), assistantMsg],
          };
        }
        return session;
      }));

      // Increment unread count if chat window is closed
      if (viewMode === VIEW_MODES.CLOSED) {
        setUnreadCount(count => count + 1);
      }

      // Auto-play speech if enabled in settings and message contains content/summary
      if (targetSessionId === activeSessionId) {
        speechService.handleAutoPlayNewMessage(assistantMsg);
      }
    } catch (err) {
      if (err.message !== 'Query request was cancelled.') {
        console.error('Error sending message:', err);
        const errorMsg = {
          id: `msg_err_${Date.now()}`,
          role: ROLES.ASSISTANT,
          content: err.message || 'Sorry, I ran into an issue connecting to the service. Please try again.',
          timestamp: new Date().toISOString(),
          sessionId: targetSessionId,
          layer: targetLayer,
          department: targetDept,
        };
        setSessions(prev => prev.map(session => {
          if (session.id === targetSessionId) {
            return {
              ...session,
              messages: [...(session.messages || []), errorMsg],
            };
          }
          return session;
        }));
      }
    } finally {
      setLoadingSessions(prev => {
        const next = { ...prev };
        delete next[targetSessionId];
        return next;
      });
      setSessionProgress(prev => {
        const next = { ...prev };
        delete next[targetSessionId];
        return next;
      });
      delete activeRequestsRef.current[targetSessionId];
    }
  }, [activeSessionId, activeLayer, activeDepartment, sessions, loadingSessions, viewMode, createNewSession, canAccessChatbot, isChatDisabledBySecurity]);

  const value = useMemo(() => ({
    viewMode,
    isChatOpen: viewMode !== VIEW_MODES.CLOSED,
    isFullscreen: viewMode === VIEW_MODES.FULLSCREEN,

    // Layer & SDUI Privileges State
    activeLayer,
    setActiveLayer,
    activeDepartment,
    activeDepartments,
    setActiveDepartment,
    toggleDepartment,
    selectAllDepartments,
    selectSingleDepartment,
    SCHEMA_DEPARTMENTS,
    isSchemaEnabled,
    setIsSchemaEnabled,
    currentLayerSessions,
    sduiPrivileges,
    updateSduiPrivileges,
    canAccessChatbot,
    allowChatbotAccess: canAccessChatbot,
    isDevToolsProtected,
    isChatDisabledBySecurity,
    isChatDisabledDueToDevTools: isChatDisabledBySecurity,
    resetSecurityLock,
    securityToast,
    showSecurityToast,
    isDevToolsOpen,

    connectionStatus,
    isConnected: connectionStatus === WS_CONNECTION_STATUS.CONNECTED,
    activeProgress,
    loadingSessions,
    isSessionLoading,

    sessions,
    activeSessionId,
    activeSession,
    messages,

    isLoading,
    unreadCount,

    suggestionLayout,
    setSuggestionLayout,

    suggestionsDisabled,
    setSuggestionsDisabled,

    inputText,
    setInputText,

    activeRightView,
    setActiveRightView,
    selectedSchemaGroup,
    setSelectedSchemaGroup,
    openAboutView,
    closeAboutView,

    openChat,
    closeChat,
    toggleFullscreen,
    markAsRead,

    sendMessage,
    cancelCurrentRequest,

    createNewSession,
    loadSession,
    loadOlderMessages,
    deleteSession,

    clearChat,
    clearAllSessions,

    // Turn-based chat pagination metadata
    hasMoreMessages: Boolean(sessionPagination[activeSessionId]?.hasMore),
    isLoadingOlder: Boolean(sessionPagination[activeSessionId]?.isLoadingOlder),
    sessionPagination,
    chatHistoryPageLimit: Number(sduiPrivileges?.chatHistoryPageLimit || sduiPrivileges?.chatPageLimit || 10),

    // User Identity from JWT
    username,
    userId: username,
    userDisplayName,

    // SDUI & RBAC Governance
    syncSduiSettings,
    userRole: sduiPrivileges?.role || chatStorage.getUserRole() || 'Citizen Viewer',
    isUserActive: sduiPrivileges?.is_active ?? true,
    canShowAboutSection: sduiPrivileges?.showAboutSection ?? true,
  }), [
    viewMode,
    activeLayer,
    setActiveLayer,
    activeDepartment,
    activeDepartments,
    setActiveDepartment,
    toggleDepartment,
    selectAllDepartments,
    selectSingleDepartment,
    SCHEMA_DEPARTMENTS,
    isSchemaEnabled,
    setIsSchemaEnabled,
    currentLayerSessions,
    sduiPrivileges,
    updateSduiPrivileges,
    canAccessChatbot,
    isDevToolsProtected,
    isChatDisabledBySecurity,
    resetSecurityLock,
    securityToast,
    showSecurityToast,
    isDevToolsOpen,
    connectionStatus,
    activeProgress,
    loadingSessions,
    isSessionLoading,
    sessions,
    activeSessionId,
    activeSession,
    messages,
    isLoading,
    unreadCount,
    suggestionLayout,
    suggestionsDisabled,
    inputText,
    activeRightView,
    selectedSchemaGroup,
    openAboutView,
    closeAboutView,
    setSuggestionLayout,
    setSuggestionsDisabled,
    openChat,
    closeChat,
    toggleFullscreen,
    markAsRead,
    sendMessage,
    cancelCurrentRequest,
    createNewSession,
    loadSession,
    loadOlderMessages,
    sessionPagination,
    deleteSession,
    clearChat,
    clearAllSessions,
    syncSduiSettings,
    username,
    userDisplayName,
  ]);

  return (
    <ChatbotContext.Provider value={value}>
      {children}
    </ChatbotContext.Provider>
  );
};

export default ChatbotProvider;
