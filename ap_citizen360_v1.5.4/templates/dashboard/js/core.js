// Base path detection:
    // 1. Injected window.__BASE_PATH__ (from backend template rendering or env var)
    // 2. Dynamic detection from current URL path (e.g. /some_path/dashboard -> /some_path)
    const getBasePath = () => {
      if (typeof window.__BASE_PATH__ === 'string') {
        return window.__BASE_PATH__.replace(/\/+$/, '');
      }
      const pathname = window.location.pathname;
      const idx = pathname.indexOf('/dashboard');
      if (idx > 0) {
        return pathname.substring(0, idx).replace(/\/+$/, '');
      }
      return '';
    };
    const BASE_PATH = getBasePath();

    // State Store
    let currentTheme = localStorage.getItem('rbac_dashboard_theme') || 'light';
    let appRoles = [];
    let appUniversalControls = [];
    let appUsers = [];
    let appAudits = [];

    // Core Privileges Definition
    const CORE_PRIVILEGES_META = [
      { key: "allow_chatbot_access", label: "Show Chatbot", desc: "Controls visibility of the Chatbot launcher toggle icon and conversational AI access." },
      { key: "schema_layer", label: "Schema Layer Access", desc: "Allows querying schema metadata & DDL definitions." },
      { key: "about_section", label: "About & Data Dictionary", desc: "Access to canonical schema metadata & about documentation." },
      { key: "allow_download", label: "Data Export (CSV/Excel)", desc: "Download query results as CSV or Excel files." },
      { key: "allow_copy", label: "Copy Tables & SQL", desc: "Clipboard copy permission for queries & data." },
      { key: "content_copy_protection", label: "Content Copy Protection", desc: "Suppresses text selection & context menu." },
      { key: "devtools_protection", label: "DevTools Guard", desc: "Detects and blocks browser developer console keys." },
      { key: "pii_access", label: "PII Access", desc: "Access to citizen personally identifiable information (Aadhaar, personal details)." }
    ];

    // Theme Setup
    function applyTheme(theme) {
      document.documentElement.setAttribute('data-theme', theme);
      localStorage.setItem('rbac_dashboard_theme', theme);
      document.getElementById('themeToggleText').textContent = theme === 'dark' ? 'Light' : 'Dark';
    }
    applyTheme(currentTheme);

    document.getElementById('themeToggleBtn').addEventListener('click', () => {
      currentTheme = currentTheme === 'dark' ? 'light' : 'dark';
      applyTheme(currentTheme);
    });

    // Toast Alert Helper
    function showToast(message, type = 'success') {
      const container = document.getElementById('toastContainer');
      const toast = document.createElement('div');
      toast.className = `toast toast-${type}`;
      toast.innerHTML = `
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          ${type === 'success' ? '<polyline points="20 6 9 17 4 12"/>' : '<circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/>'}
        </svg>
        <span>${message}</span>
      `;
      container.appendChild(toast);
      setTimeout(() => {
        toast.style.opacity = '0';
        toast.style.transform = 'translateX(30px)';
        setTimeout(() => toast.remove(), 250);
      }, 3500);
    }

    // Modal Helpers
    function openModal(id) { document.getElementById(id).classList.add('active'); }
    function closeModal(id) { document.getElementById(id).classList.remove('active'); }

    // Tab Switching - Synchronized Top Bar & Expanding Side Nav
    function switchTab(target) {
      if (!target) return;
      document.querySelectorAll('.tab-btn').forEach(b => {
        b.classList.toggle('active', b.getAttribute('data-tab') === target);
      });
      document.querySelectorAll('.side-nav-btn').forEach(b => {
        b.classList.toggle('active', b.getAttribute('data-tab') === target);
      });
      document.querySelectorAll('.tab-panel').forEach(p => {
        p.classList.toggle('active', p.id === `tab-${target}`);
      });

      if (target === 'queries') {
        loadQueryStats();
        loadQueryUsers();
      } else if (target === 'cache') {
        loadCacheStatus();
      } else if (target === 'logs') {
        startLogsStream();
      } else if (target === 'audits') {
        loadAudits();
      }
    }

    document.querySelectorAll('.tab-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        switchTab(btn.getAttribute('data-tab'));
      });
    });

    document.querySelectorAll('.side-nav-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        switchTab(btn.getAttribute('data-tab'));
      });
    });

    // Logout
    document.getElementById('logoutBtn').addEventListener('click', async () => {
      try {
        await fetch(`${BASE_PATH}/dashboard/logout`);
      } catch (e) {}
      window.location.href = `${BASE_PATH}/dashboard/login`;
    });

    // Fetch Overview Metrics
    async function loadMetrics() {
      try {
        const res = await fetch(`${BASE_PATH}/api/admin/overview`);
        if (res.status === 401) { window.location.href = `${BASE_PATH}/dashboard/login`; return; }
        const data = await res.json();
        document.getElementById('metricTotalUsers').textContent = data.total_users || 0;
        document.getElementById('metricActiveUsers').textContent = `${data.active_users || 0} Active`;
        document.getElementById('metricTotalRoles').textContent = data.total_roles || 0;
        document.getElementById('metricTotalAudits').textContent = data.total_audits || 0;

        const univStatusEl = document.getElementById('metricUniversalStatus');
        const univSubtextEl = document.getElementById('metricUniversalSubtext');
        univStatusEl.textContent = `${data.active_universal} / ${data.total_universal}`;
        if (data.universal_all_green) {
          univSubtextEl.innerHTML = '<span class="badge badge-success">All Active Worldwide</span>';
        } else {
          univSubtextEl.innerHTML = '<span class="badge badge-danger">Restricted (Kill-Switch Active)</span>';
        }
      } catch (e) {
        console.error('Failed to load metrics:', e);
      }
    }

// Change Password
    document.getElementById('changePasswordBtn').addEventListener('click', () => {
      openModal('changePasswordModal');
    });

    document.getElementById('changePasswordForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const old_password = document.getElementById('oldPassword').value;
      const new_password = document.getElementById('newPassword').value;

      try {
        const res = await fetch(`${BASE_PATH}/api/admin/change-password`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ old_password, new_password })
        });
        const data = await res.json();
        if (res.ok) {
          showToast('Admin password changed successfully!');
          closeModal('changePasswordModal');
          document.getElementById('changePasswordForm').reset();
        } else {
          showToast(data.detail || 'Failed to change password', 'error');
        }
      } catch (err) {
        showToast('Error changing password', 'error');
      }
    });

    // ══════════════════════════════════════════════════════════════════════════
    // MODULAR PAGE & ACTION ROUTER
    // ══════════════════════════════════════════════════════════════════════════

    // Synchronized Tab & Page Switcher with URL Parameter Reflection
    function switchTab(target, pushUrl = true, action = null) {
      if (!target) return;
      
      document.querySelectorAll('.tab-btn').forEach(b => {
        b.classList.toggle('active', b.getAttribute('data-tab') === target);
      });
      document.querySelectorAll('.side-nav-btn').forEach(b => {
        b.classList.toggle('active', b.getAttribute('data-tab') === target);
      });
      document.querySelectorAll('.tab-panel').forEach(p => {
        p.classList.toggle('active', p.id === `tab-${target}`);
      });

      if (pushUrl && window.history && window.history.pushState) {
        const url = new URL(window.location.href);
        url.searchParams.set('page', target);
        if (action) {
          url.searchParams.set('action', action);
        } else {
          url.searchParams.delete('action');
        }
        window.history.pushState({ page: target, action: action }, '', url.toString());
      }

      // Lazy Data Loaders per Module
      if (target === 'queries') {
        loadQueryStats();
        loadQueryUsers();
      } else if (target === 'universal') {
        loadUniversalControls();
      } else if (target === 'roles') {
        loadRoles();
      } else if (target === 'users') {
        loadUsers();
        loadDeletedUsers();
      } else if (target === 'cache') {
        loadCacheStatus();
      } else if (target === 'logs') {
        startLogsStream();
      } else if (target === 'audits') {
        loadAudits();
      }

      // Execute Action if specified
      if (action) {
        setTimeout(() => handleAction(action), 150);
      }
    }

    // Dispatch Action Hook for deep linking (?page=xxx&action=yyy)
    function handleAction(actionName, params = {}) {
      if (!actionName) return;
      const act = actionName.toLowerCase().trim();
      
      if (act === 'create_role') {
        openModal('createRoleModal');
      } else if (act === 'add_user') {
        openModal('addUserModal');
      } else if (act === 'change_password') {
        openModal('changePasswordModal');
      } else if (act === 'import_cache') {
        triggerImportCache();
      } else if (act === 'clear_cache' || act === 'delete_cache') {
        confirmDeleteCache();
      } else if (act === 'backup_cache') {
        backupCache();
      } else if (act === 'export_audits') {
        document.getElementById('exportAuditCsvBtn')?.click();
      } else if (act === 'export_logs') {
        document.getElementById('exportLogsBtn')?.click();
      } else if (act === 'pause_logs') {
        if (!logsStreamPaused) document.getElementById('toggleLogsPauseBtn')?.click();
      } else if (act === 'resume_logs') {
        if (logsStreamPaused) document.getElementById('toggleLogsPauseBtn')?.click();
      } else if (act === 'refresh_queries') {
        document.getElementById('refreshQueriesBtn')?.click();
      } else if (act === 'user') {
        const urlParams = new URLSearchParams(window.location.search);
        const user = urlParams.get('user') || params.user;
        if (user) selectQueryUser(user);
      }
    }

    // Listen to Browser Back / Forward History Navigation
    window.addEventListener('popstate', (e) => {
      const params = new URLSearchParams(window.location.search);
      const page = params.get('page') || window.__ACTIVE_PAGE__ || 'queries';
      const action = params.get('action') || null;
      switchTab(page, false, action);
    });
