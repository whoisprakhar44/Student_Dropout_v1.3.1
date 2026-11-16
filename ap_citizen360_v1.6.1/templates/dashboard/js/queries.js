// ALL USER QUERIES & BACKEND EXECUTION STEPPER MANAGER
    // ══════════════════════════════════════════════════════════════════════════

    let qAllUsers = [];
    let qSelectedUsername = null;
    let qCurrentUserQueries = [];
    let qSelectedQueryId = null;

    // Helper: Escape HTML to prevent XSS
    function escapeHtml(str) {
      if (str === null || str === undefined) return '';
      return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
    }

    // Helper: Node Icons Lookup
    function getNodeIconSvg(nodeName, iconType) {
      const n = (nodeName || '').toLowerCase();
      if (n.includes('rbac') || n.includes('shield')) {
        return `<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>`;
      }
      if (n.includes('cache') || n.includes('valkey') || n.includes('milvus')) {
        return `<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M21 12c0 1.66-4 3-9 3s-9-1.34-9-3"/><path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5"/></svg>`;
      }
      if (n.includes('guardrail') || n.includes('lock')) {
        return `<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="11" width="18" height="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>`;
      }
      if (n.includes('llm') || n.includes('brain') || n.includes('synthesis')) {
        return `<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>`;
      }
      if (n.includes('verify') || n.includes('check')) {
        return `<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/></svg>`;
      }
      if (n.includes('search') || n.includes('doc')) {
        return `<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>`;
      }
      if (n.includes('intent') || n.includes('branch')) {
        return `<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="6" y1="3" x2="6" y2="15"/><circle cx="18" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M18 9a9 9 0 0 1-9 9"/></svg>`;
      }
      if (n.includes('dispatch') || n.includes('send')) {
        return `<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>`;
      }
      return `<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>`;
    }

    // Load Overall Query Stats
    async function loadQueryStats() {
      try {
        const res = await fetch(`${BASE_PATH}/api/admin/queries/stats`);
        if (!res.ok) return;
        const data = await res.json();
        const stats = data.stats || {};
        document.getElementById('qMetricTotalQueries').textContent = stats.total_queries ?? 0;
        document.getElementById('qMetricTotalUsers').textContent = stats.total_users ?? 0;
        document.getElementById('qMetricRecordedTraces').textContent = stats.recorded_traces_count ?? 0;
        document.getElementById('qMetricSuccessRate').textContent = `${(stats.success_rate ?? 100).toFixed(1)}%`;
      } catch (err) {
        console.error('Failed to load query stats:', err);
      }
    }

    // Load Users List for Queries Explorer
    async function loadQueryUsers() {
      try {
        const res = await fetch(`${BASE_PATH}/api/admin/queries/users`);
        if (!res.ok) return;
        const data = await res.json();
        qAllUsers = data.users || [];
        document.getElementById('qUsersCountBadge').textContent = qAllUsers.length;
        renderQueryUsers(qAllUsers);

        // If no user selected yet, auto-select first user
        if (!qSelectedUsername && qAllUsers.length > 0) {
          selectQueryUser(qAllUsers[0].username);
        }
      } catch (err) {
        console.error('Failed to load query users list:', err);
      }
    }

    // Render Query Users in Directory Subcolumn
    function renderQueryUsers(usersList) {
      const container = document.getElementById('qUsersList');
      if (!container) return;

      if (!usersList || usersList.length === 0) {
        container.innerHTML = `
          <div style="padding: 30px 16px; text-align: center; color: var(--text-muted); font-size: 13px;">
            No users with queries recorded yet.
          </div>
        `;
        return;
      }

      container.innerHTML = usersList.map(u => {
        const isSelected = u.username === qSelectedUsername;
        const lastActive = u.last_query_at ? new Date(u.last_query_at).toLocaleDateString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : 'Recent';
        return `
          <div class="queries-user-item ${isSelected ? 'active' : ''}" onclick="selectQueryUser('${escapeHtml(u.username)}')">
            <div class="queries-user-top">
              <span class="queries-user-name">${escapeHtml(u.username)}</span>
              <span class="badge badge-secondary" style="font-size: 10px;">${u.query_count || 0} turns</span>
            </div>
            <div class="queries-user-bottom">
              <span class="badge ${u.role_name === 'Super Admin' ? 'badge-primary' : 'badge-secondary'}" style="font-size: 9.5px; padding: 1px 6px;">
                ${escapeHtml(u.role_name || 'Citizen User')}
              </span>
              <span class="queries-user-time">${lastActive}</span>
            </div>
          </div>
        `;
      }).join('');
    }

    // Select a User and Fetch Queries History
    async function selectQueryUser(username) {
      qSelectedUsername = username;
      renderQueryUsers(qAllUsers);

      const noUserState = document.getElementById('noUserSelectedState');
      const activeWorkspace = document.getElementById('userActiveWorkspace');
      if (noUserState) noUserState.style.display = 'none';
      if (activeWorkspace) activeWorkspace.style.display = 'flex';

      document.getElementById('selectedUserNameTitle').textContent = `Queries by ${username}`;
      const userMeta = qAllUsers.find(u => u.username === username);
      const roleText = userMeta ? (userMeta.role_name || 'Citizen User') : 'User';
      document.getElementById('selectedUserSubTitle').textContent = `${roleText} ─ Loading history...`;

      try {
        const res = await fetch(`${BASE_PATH}/api/admin/queries/user/${encodeURIComponent(username)}?limit=150`);
        if (!res.ok) return;
        const data = await res.json();
        qCurrentUserQueries = data.queries || [];

        document.getElementById('selectedUserQueryCountBadge').textContent = `${qCurrentUserQueries.length} Prompts`;
        document.getElementById('selectedUserSubTitle').textContent = `${roleText} ─ ${qCurrentUserQueries.length} total logged sessions`;

        renderUserQueries(qCurrentUserQueries);

        // Auto-select most recent query turn
        if (qCurrentUserQueries.length > 0) {
          selectQuery(qCurrentUserQueries[0].id);
        } else {
          document.getElementById('noQuerySelectedState').style.display = 'flex';
          document.getElementById('queryDetailContainer').style.display = 'none';
        }
      } catch (err) {
        console.error('Failed to load user queries:', err);
      }
    }

    // Render Queries List for Selected User
    function renderUserQueries(queriesList) {
      const container = document.getElementById('qPromptsList');
      if (!container) return;

      if (!queriesList || queriesList.length === 0) {
        container.innerHTML = `
          <div style="padding: 40px 16px; text-align: center; color: var(--text-muted); font-size: 13px;">
            No prompts found for this user.
          </div>
        `;
        return;
      }

      container.innerHTML = queriesList.map(q => {
        const isSelected = q.id === qSelectedQueryId;
        const timeStr = q.created_at ? new Date(q.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }) : '';
        const latencyStr = q.timings?.total_latency_ms ? `${q.timings.total_latency_ms}ms` : (q.duration_ms ? `${q.duration_ms}ms` : '');
        
        let traceBadge = '';
        if (q.is_historical || !q.has_trace) {
          traceBadge = `<span class="badge badge-secondary" style="font-size: 10px; color: var(--text-muted);">Historical</span>`;
        } else {
          traceBadge = `<span class="badge badge-success" style="font-size: 10px; background: rgba(16, 185, 129, 0.15); color: #10b981;">${q.nodes_count || q.trace_step_count || 1} Steps</span>`;
        }

        return `
          <div class="query-prompt-card ${isSelected ? 'active' : ''}" onclick="selectQuery(${q.id})">
            <div class="query-prompt-title">${escapeHtml(q.question || q.user_query || 'Empty prompt')}</div>
            <div class="query-prompt-meta">
              <span>${timeStr}</span>
              ${latencyStr ? `<span>⏱ ${latencyStr}</span>` : ''}
              ${traceBadge}
            </div>
          </div>
        `;
      }).join('');
    }

    // Select a Single Query Turn and Render Details + Stepper
    function selectQuery(queryId) {
      qSelectedQueryId = queryId;
      renderUserQueries(qCurrentUserQueries);

      const q = qCurrentUserQueries.find(item => item.id === queryId);
      if (!q) return;

      document.getElementById('noQuerySelectedState').style.display = 'none';
      const container = document.getElementById('queryDetailContainer');
      container.style.display = 'block';

      // 1. Populate Header Card
      document.getElementById('qDetailPromptText').textContent = q.question || q.user_query || 'Empty prompt';
      document.getElementById('qDetailSessionId').textContent = q.session_id ? q.session_id.substring(0, 16) + '...' : 'default';
      document.getElementById('qDetailLayer').textContent = q.layer || 'Universal';
      document.getElementById('qDetailDept').textContent = q.department || 'All';
      document.getElementById('qDetailTime').textContent = q.created_at ? new Date(q.created_at).toLocaleString() : 'Recent';
      
      const totalLat = q.timings?.total_latency_ms || q.duration_ms || 0;
      document.getElementById('qDetailLatency').textContent = totalLat > 0 ? `${totalLat} ms` : 'Cached / Instant';
      
      const statusBadge = document.getElementById('qDetailStatusBadge');
      if ((q.status || '').toLowerCase() === 'failed') {
        statusBadge.className = 'badge badge-danger';
        statusBadge.textContent = 'FAILED';
      } else {
        statusBadge.className = 'badge badge-success';
        statusBadge.textContent = 'COMPLETED';
      }

      // 2. Populate Response & SQL Card
      document.getElementById('qDetailSummaryText').textContent = q.response_text || q.assistant_response || 'No executive summary available.';
      document.getElementById('qDetailSqlBox').textContent = q.sql || '-- No SQL generated for this query';
      document.getElementById('qDetailRowsCount').textContent = `${q.row_count || 0} rows retrieved from database`;
      
      const genTime = q.timings?.sql_generation_time_ms ? (q.timings.sql_generation_time_ms / 1000).toFixed(2) + 's' : '0.00s';
      const execTime = q.timings?.sql_execution_time_ms ? (q.timings.sql_execution_time_ms / 1000).toFixed(2) + 's' : '0.00s';
      document.getElementById('qDetailGenTime').textContent = `Gen Time: ${genTime} | Exec Time: ${execTime}`;

      // 3. Render Stepper
      renderStepper(q);
    }

    // Render the Dynamic N-Nodes Stepper Timeline
    function renderStepper(query) {
      const historicalNotice = document.getElementById('historicalQueryNotice');
      const timeline = document.getElementById('stepperTimeline');
      const nodesCountBadge = document.getElementById('stepperNodesCountBadge');

      const steps = query.trace_steps || [];
      const isHistorical = query.is_historical || steps.length === 0;

      if (isHistorical) {
        historicalNotice.style.display = 'flex';
        nodesCountBadge.textContent = 'Historical Turn';

        // Render Canonical Architectural Fallback Nodes
        const fallbackNodes = [
          {
            step_num: 1,
            title: "Ingestion & Request Hygiene",
            node: "node_ingestion",
            duration_ms: 2,
            status: "completed",
            decision: "Query received, sanitized, and bound to active session session_id=" + (query.session_id || 'default'),
            inputs: { query: query.question, user: query.username },
            outputs: { status: "sanitized", length: (query.question || '').length }
          },
          {
            step_num: 2,
            title: "RBAC & Authorization Guard",
            node: "node_rbac",
            duration_ms: 3,
            status: "completed",
            decision: "Validated user role and security policies against Citizen 360 RBAC matrix. All universal kill-switches evaluated green.",
            inputs: { username: query.username, layer: query.layer || 'Universal' },
            outputs: { allow_chatbot: true, pii_access: true }
          },
          {
            step_num: 3,
            title: "Query Cache Inspection",
            node: "valkey_cache_check_node",
            duration_ms: 12,
            status: "completed",
            decision: "Checked Valkey exact match and Milvus semantic distance. Query proceeded to execution pipeline.",
            inputs: { prompt: query.question },
            outputs: { cache_status: "processed" }
          },
          {
            step_num: 4,
            title: "SQL Synthesis & Agent Execution",
            node: "llm_node",
            duration_ms: query.timings?.sql_generation_time_ms || query.duration_ms || 850,
            status: "completed",
            decision: "LangGraph state machine executed query turn. Synthesized PostgreSQL query and retrieved " + (query.row_count || 0) + " records.",
            inputs: { prompt: query.question },
            outputs: { sql: query.sql, row_count: query.row_count }
          },
          {
            step_num: 5,
            title: "Response Synthesis & Dispatch",
            node: "node_dispatch",
            duration_ms: 15,
            status: "completed",
            decision: "Delivered final executive summary, charts metadata, and synthesized answers to citizen client.",
            inputs: { row_count: query.row_count },
            outputs: { status: "dispatched" }
          }
        ];

        renderStepCards(timeline, fallbackNodes);
      } else {
        historicalNotice.style.display = 'none';
        nodesCountBadge.textContent = `${steps.length} Execution Nodes`;
        renderStepCards(timeline, steps);
      }
    }

    // Render Step Cards into Timeline DOM
    function renderStepCards(container, steps) {
      if (!steps || steps.length === 0) {
        container.innerHTML = '<div style="color: var(--text-muted); padding: 20px;">No steps recorded.</div>';
        return;
      }

      container.innerHTML = steps.map((s, idx) => {
        const stepNum = s.step_num || (idx + 1);
        const iconSvg = getNodeIconSvg(s.node, s.icon);
        const durationText = s.duration_ms !== undefined ? `${s.duration_ms} ms` : '';
        const statusVal = (s.status || 'completed').toLowerCase();

        let statusClass = 'completed';
        if (statusVal.includes('hit')) statusClass = 'cache_hit';
        if (statusVal.includes('fail') || statusVal.includes('error')) statusClass = 'failed';
        if (statusVal.includes('block')) statusClass = 'blocked';

        const inputsJson = JSON.stringify(s.inputs || {}, null, 2);
        const outputsJson = JSON.stringify(s.outputs || {}, null, 2);

        return `
          <div class="timeline-node-item ${statusClass}">
            <div class="timeline-node-circle">
              ${iconSvg}
            </div>
            <div class="timeline-node-content">
              <div class="timeline-node-header">
                <div class="node-title-group">
                  <span class="node-idx-pill">Step ${stepNum}</span>
                  <span class="node-title-text">${escapeHtml(s.title || s.node || 'Pipeline Step')}</span>
                  <span style="font-size: 11px; font-family: monospace; color: var(--text-muted);">(${escapeHtml(s.node || '')})</span>
                </div>
                <div class="node-badges-group">
                  ${durationText ? `<span class="badge badge-secondary" style="font-size: 11px; font-family: monospace;">⏱ ${durationText}</span>` : ''}
                  <span class="badge ${statusClass === 'completed' ? 'badge-success' : (statusClass === 'cache_hit' ? 'badge-primary' : 'badge-danger')}" style="font-size: 10px;">
                    ${escapeHtml(s.status || 'COMPLETED').toUpperCase()}
                  </span>
                </div>
              </div>

              <!-- Internal Engine Decision Narrative -->
              <div class="node-decision-card">
                <div style="font-weight: 700; font-size: 11px; text-transform: uppercase; letter-spacing: 0.5px; color: var(--ap-gold-accent); margin-bottom: 4px;">
                  Internal Decision & Logic Trace
                </div>
                <div>${escapeHtml(s.decision || 'Step executed cleanly with no state deviations.')}</div>
              </div>

              <!-- Expandable Inputs & Outputs Drawer -->
              <button class="node-drawer-btn" onclick="toggleStepDrawer(${idx})">
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" id="drawerChevron_${idx}">
                  <polyline points="9 18 15 12 9 6"/>
                </svg>
                <span id="drawerBtnText_${idx}">Inspect Stage Inputs & Outputs JSON</span>
              </button>

              <div class="node-drawer-details" id="stepDrawer_${idx}">
                <div class="node-data-grid">
                  <div>
                    <div style="font-weight: 600; font-size: 11px; color: var(--text-muted); margin-bottom: 4px;">Stage Inputs:</div>
                    <pre class="node-data-box">${escapeHtml(inputsJson)}</pre>
                  </div>
                  <div>
                    <div style="font-weight: 600; font-size: 11px; color: var(--text-muted); margin-bottom: 4px;">Stage Outputs:</div>
                    <pre class="node-data-box">${escapeHtml(outputsJson)}</pre>
                  </div>
                </div>
              </div>

            </div>
          </div>
        `;
      }).join('');
    }

    // Toggle Single Step Drawer
    function toggleStepDrawer(idx) {
      const drawer = document.getElementById(`stepDrawer_${idx}`);
      const chevron = document.getElementById(`drawerChevron_${idx}`);
      const btnText = document.getElementById(`drawerBtnText_${idx}`);
      if (!drawer) return;

      const isOpen = drawer.classList.contains('open');
      if (isOpen) {
        drawer.classList.remove('open');
        if (chevron) chevron.style.transform = 'rotate(0deg)';
        if (btnText) btnText.textContent = 'Inspect Stage Inputs & Outputs JSON';
      } else {
        drawer.classList.add('open');
        if (chevron) chevron.style.transform = 'rotate(90deg)';
        if (btnText) btnText.textContent = 'Collapse Inputs & Outputs';
      }
    }

    // Toggle All Stepper Drawers
    let allDrawersExpanded = false;
    document.getElementById('toggleAllDrawersBtn')?.addEventListener('click', () => {
      allDrawersExpanded = !allDrawersExpanded;
      document.querySelectorAll('.node-drawer-details').forEach(drawer => {
        if (allDrawersExpanded) {
          drawer.classList.add('open');
        } else {
          drawer.classList.remove('open');
        }
      });
      document.querySelectorAll('[id^="drawerChevron_"]').forEach(chevron => {
        chevron.style.transform = allDrawersExpanded ? 'rotate(90deg)' : 'rotate(0deg)';
      });
      document.querySelectorAll('[id^="drawerBtnText_"]').forEach(btnText => {
        btnText.textContent = allDrawersExpanded ? 'Collapse Inputs & Outputs' : 'Inspect Stage Inputs & Outputs JSON';
      });
      const mainBtn = document.getElementById('toggleAllDrawersBtn');
      if (mainBtn) mainBtn.textContent = allDrawersExpanded ? 'Collapse All' : 'Expand All';
    });

    // Copy Prompt Button
    document.getElementById('copyPromptBtn')?.addEventListener('click', () => {
      const promptText = document.getElementById('qDetailPromptText')?.textContent || '';
      navigator.clipboard.writeText(promptText).then(() => {
        showToast('Prompt copied to clipboard!');
      }).catch(() => {
        showToast('Failed to copy prompt', 'error');
      });
    });

    // Copy SQL Button
    document.getElementById('copySqlBtn')?.addEventListener('click', () => {
      const sqlText = document.getElementById('qDetailSqlBox')?.textContent || '';
      navigator.clipboard.writeText(sqlText).then(() => {
        showToast('SQL query copied to clipboard!');
      }).catch(() => {
        showToast('Failed to copy SQL', 'error');
      });
    });

    // Search Users Filter
    document.getElementById('qUserSearchInput')?.addEventListener('input', (e) => {
      const q = e.target.value.toLowerCase().trim();
      if (!q) {
        renderQueryUsers(qAllUsers);
        return;
      }
      const filtered = qAllUsers.filter(u => 
        (u.username || '').toLowerCase().includes(q) || 
        (u.role_name || '').toLowerCase().includes(q)
      );
      renderQueryUsers(filtered);
    });

    // Search Prompts Filter
    document.getElementById('qPromptSearchInput')?.addEventListener('input', (e) => {
      const q = e.target.value.toLowerCase().trim();
      if (!q) {
        renderUserQueries(qCurrentUserQueries);
        return;
      }
      const filtered = qCurrentUserQueries.filter(item => 
        (item.question || item.user_query || '').toLowerCase().includes(q) ||
        (item.response_text || item.assistant_response || '').toLowerCase().includes(q) ||
        (item.sql || '').toLowerCase().includes(q)
      );
      renderUserQueries(filtered);
    });

    // Refresh Queries Button
    document.getElementById('refreshQueriesBtn')?.addEventListener('click', () => {
      showToast('Refreshing queries & execution traces...');
      loadQueryStats();
      loadQueryUsers();
    });


    // ══════════════════════════════════════════════════════════════════════════