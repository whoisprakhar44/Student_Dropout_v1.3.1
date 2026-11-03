// User Privileges Management
    let activePrivUser = null;

    function openUserPrivilegesModal(username, focusKey = null) {
      let user = appUsers.find(u => u.username === username);
      if (!user) {
        for (const r of appRoles) {
          if (r.assigned_users) {
            const found = r.assigned_users.find(u => u.username === username);
            if (found) {
              user = Object.assign({}, found);
              user.role_name = user.role_name || r.name;
              break;
            }
          }
        }
      }
      if (!user) return;
      activePrivUser = user;

      document.getElementById('userPrivModalUsername').textContent = user.preferred_username || user.username;
      document.getElementById('userPrivModalRoleName').textContent = user.role_name || 'Default Role';

      renderUserPrivilegesList(user, focusKey);
      openModal('userPrivilegesModal');
    }

    function renderUserPrivilegesList(user, focusKey = null) {
      const wrap = document.getElementById('userPrivTableWrap');
      const overrides = user.privilege_overrides || {};
      const role = appRoles.find(r => r.name === user.role_name || r.id === user.role_id) || {};
      const rolePrivs = role.privileges || {};

      let tableHtml = `
        <table style="width: 100%; border-collapse: collapse; font-size: 12.5px;">
          <thead>
            <tr style="background: var(--surface-card);">
              <th style="padding: 10px 14px; text-align: left; border-bottom: 1px solid var(--border-color); color: var(--text-muted); width: 38%;">Privilege</th>
              <th style="padding: 10px 14px; text-align: center; border-bottom: 1px solid var(--border-color); color: var(--text-muted); width: 18%;">Role Default</th>
              <th style="padding: 10px 14px; text-align: center; border-bottom: 1px solid var(--border-color); color: var(--text-muted); width: 18%;">Effective Status</th>
              <th style="padding: 10px 14px; text-align: right; border-bottom: 1px solid var(--border-color); color: var(--text-muted); width: 26%;">User Override</th>
            </tr>
          </thead>
          <tbody>
      `;

      CORE_PRIVILEGES_META.forEach(p => {
        const isRoleGranted = Boolean(rolePrivs[p.key]);
        const isEffective = Boolean(user.effective_privileges && user.effective_privileges[p.key]);
        const hasOverride = (overrides[p.key] !== undefined);
        const overrideVal = hasOverride ? (overrides[p.key] ? 'grant' : 'deny') : 'inherit';
        const isChatbot = (p.key === 'allow_chatbot_access');
        const isFocused = (p.key === focusKey);

        const highlightStyle = isFocused || (isChatbot && focusKey === null)
          ? 'background: rgba(59, 130, 246, 0.08);' 
          : '';

        tableHtml += `
          <tr style="border-bottom: 1px solid var(--border-color); ${highlightStyle}">
            <td style="padding: 10px 14px;">
              <div style="font-weight: 600; color: ${isChatbot ? 'var(--ap-gold-accent)' : 'var(--text-color)'}; display: flex; align-items: center; gap: 6px;">
                ${isChatbot ? '🤖 ' : ''}${escapeHtml(p.label)}
                ${isChatbot ? '<span class="badge badge-primary" style="font-size: 9px;">SDUI FLAG</span>' : ''}
              </div>
              <div style="font-size: 11px; color: var(--text-muted); margin-top: 2px;">${escapeHtml(p.desc)}</div>
            </td>
            <td style="padding: 10px 14px; text-align: center;">
              <span class="badge ${isRoleGranted ? 'badge-success' : 'badge-danger'}" style="font-size: 10.5px;">
                ${isRoleGranted ? 'Granted' : 'Revoked'}
              </span>
            </td>
            <td style="padding: 10px 14px; text-align: center;">
              <span class="badge ${isEffective ? 'badge-success' : 'badge-danger'}" style="font-size: 10.5px;">
                ${isEffective ? '✓ Granted' : '✕ Revoked'}
              </span>
              ${hasOverride ? '<div style="font-size: 10px; color: var(--ap-gold-accent); margin-top: 2px; font-weight: 600;">(Overridden)</div>' : ''}
            </td>
            <td style="padding: 10px 14px; text-align: right;">
              <select style="background: var(--surface-color); color: var(--text-color); border: 1px solid var(--border-color); border-radius: 6px; padding: 4px 8px; font-size: 11.5px; cursor: pointer;"
                      onchange="saveUserOverride('${escapeHtml(user.username)}', '${p.key}', this.value)">
                <option value="inherit" ${overrideVal === 'inherit' ? 'selected' : ''}>Inherit (${isRoleGranted ? 'Granted' : 'Revoked'})</option>
                <option value="grant" ${overrideVal === 'grant' ? 'selected' : ''}>Always Grant ✓</option>
                <option value="deny" ${overrideVal === 'deny' ? 'selected' : ''}>Always Block ✕</option>
              </select>
            </td>
          </tr>
        `;
      });

      tableHtml += `</tbody></table>`;
      wrap.innerHTML = tableHtml;
    }

    async function saveUserOverride(username, privilegeKey, mode) {
      let isEnabled = null;
      if (mode === 'grant') isEnabled = true;
      else if (mode === 'deny') isEnabled = false;

      try {
        const res = await fetch(`${BASE_PATH}/api/admin/users/${encodeURIComponent(username)}/override-privilege`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            privilege_key: privilegeKey,
            is_enabled: isEnabled
          })
        });
        const data = await res.json();
        if (res.ok) {
          showToast(`Privilege '${privilegeKey}' override updated for @${username}.`);
          const updatedUser = data.user;
          const uIdx = appUsers.findIndex(u => u.username === username);
          if (uIdx !== -1 && updatedUser) {
            appUsers[uIdx] = updatedUser;
            activePrivUser = updatedUser;
            renderUserPrivilegesList(updatedUser, privilegeKey);
          }
          loadUsers();
          loadMetrics();
        } else {
          showToast(data.detail || 'Failed to update privilege override', 'error');
        }
      } catch (e) {
        showToast('Error saving user privilege override', 'error');
      }
    }

    // Render Users Tab
    async function loadUsers(search = '') {
      try {
        const url = search ? `${BASE_PATH}/api/admin/users?search=${encodeURIComponent(search)}` : `${BASE_PATH}/api/admin/users`;
        const res = await fetch(url);
        const users = await res.json();
        appUsers = users;
        const tbody = document.getElementById('usersTableBody');
        tbody.innerHTML = '';

        if (!users || users.length === 0) {
          tbody.innerHTML = `<tr><td colspan="6" style="text-align: center; padding: 32px; color: var(--text-muted);">No users found. Users are automatically added upon their first authenticated request with the preset Default Role.</td></tr>`;
          return;
        }

        users.forEach(user => {
          const tr = document.createElement('tr');
          const isActive = Boolean(user.is_active);
          const isDefaultRole = user.role_name === 'Default Role';
          const tokenProps = user.token_props || {};
          const propKeys = Object.keys(tokenProps);

          // Build SSO props summary badges with prod values prominently
          let propsHtml = '';
          if (propKeys.length > 0) {
            propsHtml += '<div style="display: flex; flex-wrap: wrap; gap: 4px; align-items: center; max-width: 300px;">';
            if (user.token_role) {
              propsHtml += `<span class="badge badge-primary" title="Role in Token">Role: ${escapeHtml(user.token_role)}</span>`;
            }
            if (user.department || user.dept_id) {
              propsHtml += `<span class="badge badge-secondary" title="Department">Dept: ${escapeHtml(user.department || user.dept_id)}</span>`;
            }
            if (user.cfms_id) {
              propsHtml += `<span class="badge badge-secondary" title="CFMS ID">CFMS: ${escapeHtml(user.cfms_id)}</span>`;
            }
            if (tokenProps.distId !== undefined && tokenProps.distId !== 'All') {
              propsHtml += `<span class="badge badge-secondary" title="distId: ${escapeHtml(tokenProps.distId)}">Dist: ${escapeHtml(tokenProps.distId)}</span>`;
            }
            if (tokenProps.passwordstatus !== undefined) {
              propsHtml += `<span class="badge badge-secondary" title="passwordstatus: ${escapeHtml(tokenProps.passwordstatus)}">Pwd: ${escapeHtml(tokenProps.passwordstatus)}</span>`;
            }
            propsHtml += `
              <button class="nav-btn" style="padding: 2px 7px; font-size: 11px; margin-top: 2px;" onclick="openClaimsModal('${escapeHtml(user.username)}')">
                <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                  <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/>
                </svg>
                <span>${propKeys.length} Claims</span>
              </button>
            </div>`;
          } else {
            propsHtml = `<span style="color: var(--text-muted); font-size: 11.5px;">No SSO claims logged</span>`;
          }

          // Build role selector options
          let roleSelectHtml = `<select style="background: var(--surface-hover); border: 1px solid var(--border-color); color: var(--text-color); border-radius: 6px; padding: 5px 8px; font-size: 12px; font-weight: 600;" onchange="changeUserRole('${escapeHtml(user.username)}', this.value)">`;
          appRoles.forEach(r => {
            const isSelected = r.id === user.role_id;
            const label = r.name === 'Default Role' ? 'Default Role (Unassigned Default)' : r.name;
            roleSelectHtml += `<option value="${r.id}" ${isSelected ? 'selected' : ''}>${escapeHtml(label)}</option>`;
          });
          roleSelectHtml += `</select>`;

          // Role assignment status badge (Unassigned as default and little fadeout tint)
          let roleBadgeHtml = '';
          if (isDefaultRole) {
            roleBadgeHtml = `
              <div style="opacity: 0.72; background: rgba(148, 163, 184, 0.12); border: 1px dashed rgba(148, 163, 184, 0.4); border-radius: 6px; padding: 3px 8px; font-size: 11px; margin-top: 5px; display: inline-flex; align-items: center; gap: 5px; color: var(--text-muted); transition: opacity 0.2s;" onmouseover="this.style.opacity='1'" onmouseout="this.style.opacity='0.72'">
                <span style="display: inline-block; width: 6px; height: 6px; border-radius: 50%; background: #94a3b8; opacity: 0.6;"></span>
                <span>Unassigned (Default Role)</span>
              </div>
            `;
          } else {
            roleBadgeHtml = `
              <div style="font-size: 11px; font-weight: 600; color: var(--ap-gold-accent); margin-top: 5px; display: inline-flex; align-items: center; gap: 5px;">
                <span style="display: inline-block; width: 6px; height: 6px; border-radius: 50%; background: var(--ap-gold-accent);"></span>
                <span>Assigned: ${escapeHtml(user.role_name)}</span>
              </div>
            `;
          }

          // Effective privileges chips with clickable override management
          let effChips = '<div class="priv-chips-wrap">';
          CORE_PRIVILEGES_META.forEach(p => {
            const isGranted = Boolean(user.effective_privileges && user.effective_privileges[p.key]);
            const isOverridden = Boolean(user.privilege_overrides && user.privilege_overrides[p.key] !== undefined);
            const overrideLabel = isOverridden ? ' [Override]' : '';
            const chipClass = isGranted ? 'enabled' : 'disabled';
            const extraStyle = isOverridden ? 'border: 1px dashed var(--ap-gold-accent); font-weight: 600;' : '';
            effChips += `<span class="priv-chip ${chipClass}" style="cursor: pointer; ${extraStyle}" onclick="openUserPrivilegesModal('${escapeHtml(user.username)}', '${p.key}')" title="Click to manage ${escapeHtml(p.label)} override">${isGranted ? '✓' : '✕'} ${escapeHtml(p.label)}${overrideLabel}</span>`;
          });
          effChips += '</div>';

          const rowDisplayName = escapeHtml(user.name || user.display_name || user.preferred_username || user.username);
          const rowCfms = escapeHtml(user.cfmsId || user.cfms_id || user.username);
          tr.innerHTML = `
            <td>
              <div style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap;">
                <span style="font-weight: 700; color: var(--text-color); font-size: 13.5px; font-family: monospace;">@${rowDisplayName}</span>
                ${rowCfms && rowCfms !== rowDisplayName ? `<span class="badge badge-secondary" style="font-size: 10px;" title="CFMS / Unique ID">ID: ${rowCfms}</span>` : ''}
              </div>
              <div style="font-size: 11.5px; color: var(--text-muted); margin-top: 2px;">${escapeHtml(user.email || 'SSO User')}</div>
              ${user.cfms_id || user.cfmsId ? `<div style="font-size: 10.5px; color: var(--ap-gold-accent); margin-top: 2px; font-family: monospace;">CFMS ID: ${escapeHtml(user.cfmsId || user.cfms_id)}</div>` : ''}
            </td>
            <td>${propsHtml}</td>
            <td>
              ${roleSelectHtml}
              <div>${roleBadgeHtml}</div>
            </td>
            <td>
              <span class="badge ${isActive ? 'badge-success' : 'badge-danger'}">
                ${isActive ? 'Active' : 'Suspended'}
              </span>
            </td>
            <td>${effChips}</td>
            <td style="text-align: right;">
              <div class="action-btn-group" style="justify-content: flex-end;">
                <button class="btn-icon-sm" title="View Decoded SSO Properties" onclick="openClaimsModal('${escapeHtml(user.username)}')">
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                    <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/>
                  </svg>
                </button>
                <button class="btn-icon-sm" title="Manage User Privileges & Overrides" onclick="openUserPrivilegesModal('${escapeHtml(user.username)}')">
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                    <circle cx="12" cy="12" r="3"></circle>
                    <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z"></path>
                  </svg>
                </button>
                <button class="nav-btn" style="padding: 4px 10px; font-size: 11.5px;" onclick="toggleUserStatus('${escapeHtml(user.username)}', ${!isActive})">
                  ${isActive ? 'Suspend' : 'Activate'}
                </button>
                <button class="btn-icon-sm" title="Remove User (Move to Deleted List)" style="color: var(--rose-danger); border-color: rgba(244, 63, 94, 0.35);" onclick="deleteUser('${escapeHtml(user.username)}')">
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                    <polyline points="3 6 5 6 21 6"></polyline>
                    <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path>
                    <line x1="10" y1="11" x2="10" y2="17"></line>
                    <line x1="14" y1="11" x2="14" y2="17"></line>
                  </svg>
                </button>
              </div>
            </td>
          `;
          tbody.appendChild(tr);
        });
      } catch (e) {
        console.error('Failed to load users:', e);
      }
    }

    async function deleteUser(username) {
      if (!confirm(`Are you sure you want to remove user "${username}" from the active users list? The user will be moved to the deleted users section at the bottom.`)) {
        return;
      }
      try {
        const res = await fetch(`${BASE_PATH}/api/admin/users/${encodeURIComponent(username)}`, {
          method: 'DELETE',
        });
        const data = await res.json();
        if (res.ok) {
          showToast(`User '${username}' moved to deleted users.`);
          loadUsers();
          loadDeletedUsers();
          loadRoles();
          loadMetrics();
        } else {
          showToast(data.detail || 'Failed to remove user', 'error');
        }
      } catch (e) {
        showToast('Error removing user', 'error');
      }
    }

    async function restoreUser(username) {
      try {
        const res = await fetch(`${BASE_PATH}/api/admin/users/${encodeURIComponent(username)}/restore`, {
          method: 'POST',
        });
        const data = await res.json();
        if (res.ok) {
          showToast(`User '${username}' restored to active directory.`);
          loadUsers();
          loadDeletedUsers();
          loadRoles();
          loadMetrics();
        } else {
          showToast(data.detail || 'Failed to restore user', 'error');
        }
      } catch (e) {
        showToast('Error restoring user', 'error');
      }
    }

    async function permanentDeleteUser(username) {
      if (!confirm(`CAUTION: Are you sure you want to PERMANENTLY purge user "${username}" from the database? This cannot be undone.`)) {
        return;
      }
      try {
        const res = await fetch(`${BASE_PATH}/api/admin/users/${encodeURIComponent(username)}?permanent=true`, {
          method: 'DELETE',
        });
        const data = await res.json();
        if (res.ok) {
          showToast(`User '${username}' permanently purged.`);
          loadDeletedUsers();
          loadRoles();
          loadMetrics();
        } else {
          showToast(data.detail || 'Failed to purge user', 'error');
        }
      } catch (e) {
        showToast('Error purging user', 'error');
      }
    }

    async function loadDeletedUsers(search = '') {
      try {
        const url = search ? `${BASE_PATH}/api/admin/users/deleted?search=${encodeURIComponent(search)}` : `${BASE_PATH}/api/admin/users/deleted`;
        const res = await fetch(url);
        const deletedUsers = await res.json();
        const tbody = document.getElementById('deletedUsersTableBody');
        const badge = document.getElementById('deletedUsersBadge');
        if (badge) {
          badge.textContent = `${(deletedUsers || []).length} Removed / Quarantined`;
        }
        if (!tbody) return;
        tbody.innerHTML = '';

        if (!deletedUsers || deletedUsers.length === 0) {
          tbody.innerHTML = `<tr><td colspan="5" style="text-align: center; padding: 24px; color: var(--text-muted); font-style: italic;">No deleted or quarantined users. Active directory is clean.</td></tr>`;
          return;
        }

        deletedUsers.forEach(u => {
          const tr = document.createElement('tr');
          tr.style.background = 'rgba(244, 63, 94, 0.03)';
          const uName = escapeHtml(u.name || u.display_name || u.preferred_username || u.username);
          const uCfms = escapeHtml(u.cfmsId || u.cfms_id || u.username);
          const isSqlSuspicious = (u.delete_reason || '').toLowerCase().includes('sql') || (u.delete_reason || '').toLowerCase().includes('suspicious');
          const delDate = u.deleted_at ? new Date(u.deleted_at).toLocaleString() : (u.updated_at ? new Date(u.updated_at).toLocaleString() : 'N/A');

          tr.innerHTML = `
            <td>
              <div style="display: flex; align-items: center; gap: 6px;">
                <span style="font-weight: 700; color: ${isSqlSuspicious ? 'var(--rose-danger)' : 'var(--text-color)'}; font-family: monospace;">@${escapeHtml(u.username)}</span>
                ${isSqlSuspicious ? `<span class="badge badge-danger" style="font-size: 9.5px;">Quarantine</span>` : `<span class="badge" style="font-size: 9.5px; opacity: 0.8;">Deleted</span>`}
              </div>
              ${uCfms && uCfms !== u.username ? `<div style="font-size: 11px; color: var(--text-muted); margin-top: 2px;">ID: ${uCfms}</div>` : ''}
            </td>
            <td>
              <div style="font-weight: 600; font-size: 12.5px;">${uName}</div>
              <div style="font-size: 11px; color: var(--text-muted);">${escapeHtml(u.email || '')}</div>
            </td>
            <td>
              <div style="display: flex; align-items: flex-start; gap: 6px;">
                ${isSqlSuspicious ? `
                  <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="var(--rose-danger)" stroke-width="2" style="flex-shrink: 0; margin-top: 2px;">
                    <path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/>
                    <line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>
                  </svg>
                ` : ''}
                <span style="font-size: 12px; color: ${isSqlSuspicious ? 'var(--rose-danger)' : 'var(--text-muted)'}; font-weight: ${isSqlSuspicious ? '600' : '400'};">
                  ${escapeHtml(u.delete_reason || 'Deleted by administrator')}
                </span>
              </div>
            </td>
            <td style="font-size: 12px; color: var(--text-muted); font-family: monospace;">${delDate}</td>
            <td style="text-align: right;">
              <div class="action-btn-group" style="justify-content: flex-end; gap: 6px;">
                <button class="nav-btn" style="padding: 3px 8px; font-size: 11px;" onclick="restoreUser('${escapeHtml(u.username)}')" title="Restore user to active directory">
                  Restore
                </button>
                <button class="btn-icon-sm" style="color: var(--rose-danger); border-color: rgba(244, 63, 94, 0.4);" onclick="permanentDeleteUser('${escapeHtml(u.username)}')" title="Permanently purge user">
                  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                    <polyline points="3 6 5 6 21 6"></polyline>
                    <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path>
                  </svg>
                </button>
              </div>
            </td>
          `;
          tbody.appendChild(tr);
        });
      } catch (e) {
        console.error('Failed to load deleted users:', e);
      }
    }

    async function changeUserRole(username, roleId) {
      try {
        const res = await fetch(`${BASE_PATH}/api/admin/users/${username}`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ role_id: parseInt(roleId) })
        });
        const data = await res.json();
        if (res.ok) {
          showToast(`Reassigned '${username}' to new role.`);
          loadUsers();
          loadRoles();
        } else {
          showToast(data.detail || 'Failed to reassign role', 'error');
          loadUsers();
        }
      } catch (e) {
        showToast('Error reassigning user', 'error');
      }
    }

    async function toggleUserStatus(username, activate) {
      try {
        const res = await fetch(`${BASE_PATH}/api/admin/users/${username}`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ is_active: activate })
        });
        const data = await res.json();
        if (res.ok) {
          showToast(`User '${username}' ${activate ? 'Activated' : 'Suspended'}.`);
          loadUsers();
          loadMetrics();
        } else {
          showToast(data.detail || 'Failed to update user status', 'error');
        }
      } catch (e) {
        showToast('Error updating user', 'error');
      }
    }

    // Add User Handler
    document.getElementById('openAddUserModalBtn').addEventListener('click', () => {
      openModal('addUserModal');
    });

    document.getElementById('addUserForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const username = document.getElementById('newUsername').value.trim();
      const display_name = document.getElementById('newDisplayName').value.trim();
      const email = document.getElementById('newEmail').value.trim();
      const role_id = parseInt(document.getElementById('newUserRole').value);

      try {
        const res = await fetch(`${BASE_PATH}/api/admin/users`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ username, display_name, email, role_id })
        });
        const data = await res.json();
        if (res.ok) {
          showToast(`User '${username}' registered.`);
          closeModal('addUserModal');
          document.getElementById('addUserForm').reset();
          loadUsers();
          loadMetrics();
        } else {
          showToast(data.detail || 'Failed to register user', 'error');
        }
      } catch (e) {
        showToast('Error creating user', 'error');
      }
    });

    // Sync Users from Chat History
    document.getElementById('syncUsersBtn').addEventListener('click', async () => {
      showToast('Scanning chat history sessions for active users...', 'warning');
      try {
        const res = await fetch(`${BASE_PATH}/api/admin/users/sync`, { method: 'POST' });
        const data = await res.json();
        if (res.ok) {
          showToast(`Auto-discovery completed! Synced ${data.synced_count || 0} user(s).`);
          loadUsers();
          loadMetrics();
          loadRoles();
        } else {
          showToast(data.detail || 'Sync failed', 'error');
        }
      } catch (e) {
        showToast('Error syncing users', 'error');
      }
    });

    // User Search Debounce
    let userSearchTimer;
    document.getElementById('userSearchInput').addEventListener('input', (e) => {
      clearTimeout(userSearchTimer);
      userSearchTimer = setTimeout(() => {
        loadUsers(e.target.value);
        loadDeletedUsers(e.target.value);
      }, 300);
    });

    // Role Search Filter
    const roleSearchInput = document.getElementById('roleSearchInput');
    if (roleSearchInput) {
      roleSearchInput.addEventListener('input', (e) => {
        const q = e.target.value.toLowerCase().trim();
        const rows = document.querySelectorAll('#rolesTableBody tr');
        rows.forEach(tr => {
          const text = tr.textContent.toLowerCase();
          tr.style.display = text.includes(q) ? '' : 'none';
        });
      });
    }