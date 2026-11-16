// Render Roles Tab
    async function loadRoles() {
      try {
        const res = await fetch(`${BASE_PATH}/api/admin/roles`);
        const roles = await res.json();
        appRoles = roles;
        const tbody = document.getElementById('rolesTableBody');
        tbody.innerHTML = '';

        // Also update role select in Add User Modal
        const roleSelect = document.getElementById('newUserRole');
        roleSelect.innerHTML = '';
        roles.forEach(r => {
          const opt = document.createElement('option');
          opt.value = r.id;
          opt.textContent = `${r.name} ${r.name === 'Default Role' ? '(Unassigned Default)' : r.is_system ? '(System)' : ''}`;
          roleSelect.appendChild(opt);
        });

        roles.forEach(role => {
          const tr = document.createElement('tr');
          const isSystem = Boolean(role.is_system);
          const isActive = Boolean(role.is_active);
          const isDefaultRole = role.name === 'Default Role';

          // Build privilege chips
          let chipsHtml = '<div class="priv-chips-wrap">';
          CORE_PRIVILEGES_META.forEach(p => {
            const hasPriv = Boolean(role.privileges && role.privileges[p.key]);
            chipsHtml += `<span class="priv-chip ${hasPriv ? 'enabled' : 'disabled'}" title="${p.desc}">${hasPriv ? '✓' : '✕'} ${p.label}</span>`;
          });
          chipsHtml += '</div>';

          // Build Assigned Users with SSO token details (Unassigned default fadeout tint)
          let assignedUsersHtml = '';
          const usersList = role.assigned_users || [];
          if (isDefaultRole) {
            assignedUsersHtml += `
              <div style="display: flex; align-items: center; gap: 6px; margin-bottom: 6px;">
                <span class="badge" style="opacity: 0.72; background: rgba(148, 163, 184, 0.12); color: var(--text-muted); border: 1px dashed rgba(148, 163, 184, 0.4);">${role.user_count} User(s)</span>
                <span style="font-size: 11px; color: var(--text-muted); opacity: 0.72; font-style: italic;">Unassigned (Default Preset)</span>
              </div>
            `;
          } else {
            assignedUsersHtml += `
              <div style="display: flex; align-items: center; gap: 6px; margin-bottom: 6px;">
                <span class="badge badge-primary">${role.user_count} User(s) Assigned</span>
              </div>
            `;
          }

          if (usersList.length > 0) {
            assignedUsersHtml += `<div style="display: flex; flex-direction: column; gap: 4px; max-height: 180px; overflow-y: auto; padding-right: 4px;">`;
            usersList.forEach(u => {
              const uDisplayName = escapeHtml(u.name || u.display_name || u.preferred_username || u.username);
              const uDept = escapeHtml(u.department || '');
              const uRole = escapeHtml(u.token_role || '');
              const uCfms = escapeHtml(u.cfmsId || u.cfms_id || '');

              if (isDefaultRole) {
                // Little fadeout tint for unassigned default role users
                assignedUsersHtml += `
                  <div style="opacity: 0.72; background: rgba(148, 163, 184, 0.08); border: 1px dashed rgba(148, 163, 184, 0.35); border-radius: 6px; padding: 4px 8px; font-size: 11.5px; transition: opacity 0.2s;" onmouseover="this.style.opacity='1'" onmouseout="this.style.opacity='0.72'">
                    <div style="display: flex; align-items: center; justify-content: space-between; gap: 6px;">
                      <span style="font-weight: 700; color: var(--text-color); font-family: monospace;">@${uDisplayName}</span>
                      <button class="nav-btn" style="padding: 1px 6px; font-size: 10px;" onclick="openClaimsModal('${escapeHtml(u.username)}')">SSO</button>
                    </div>
                    <div style="display: flex; flex-wrap: wrap; gap: 3px; margin-top: 3px;">
                      ${uRole ? `<span class="badge badge-primary" style="font-size: 9.5px; padding: 1px 4px; opacity: 0.85;">Role: ${uRole}</span>` : ''}
                      ${uDept ? `<span class="badge badge-secondary" style="font-size: 9.5px; padding: 1px 4px; opacity: 0.85;">Dept: ${uDept}</span>` : ''}
                      ${uCfms ? `<span class="badge badge-secondary" style="font-size: 9.5px; padding: 1px 4px; opacity: 0.85;">CFMS: ${uCfms}</span>` : ''}
                    </div>
                  </div>
                `;
              } else {
                // Active solid styling for assigned custom/system role users
                assignedUsersHtml += `
                  <div style="background: var(--surface-hover); border: 1px solid var(--border-color); border-radius: 6px; padding: 4px 8px; font-size: 11.5px;">
                    <div style="display: flex; align-items: center; justify-content: space-between; gap: 6px;">
                      <span style="font-weight: 700; color: var(--ap-gold-accent); font-family: monospace;">@${uDisplayName}</span>
                      <button class="nav-btn" style="padding: 1px 6px; font-size: 10px;" onclick="openClaimsModal('${escapeHtml(u.username)}')">SSO</button>
                    </div>
                    <div style="display: flex; flex-wrap: wrap; gap: 3px; margin-top: 3px;">
                      ${uRole ? `<span class="badge badge-primary" style="font-size: 9.5px; padding: 1px 4px;">Role: ${uRole}</span>` : ''}
                      ${uDept ? `<span class="badge badge-secondary" style="font-size: 9.5px; padding: 1px 4px;">Dept: ${uDept}</span>` : ''}
                      ${uCfms ? `<span class="badge badge-secondary" style="font-size: 9.5px; padding: 1px 4px;">CFMS: ${uCfms}</span>` : ''}
                    </div>
                  </div>
                `;
              }
            });
            assignedUsersHtml += `</div>`;
          } else {
            assignedUsersHtml += `<span style="color: var(--text-muted); font-size: 12px; font-style: italic; opacity: 0.72;">No users currently assigned</span>`;
          }

          let roleTypeBadge = '';
          if (isDefaultRole) {
            roleTypeBadge = '<span class="badge" style="margin-top: 4px; opacity: 0.72; background: rgba(148, 163, 184, 0.12); color: var(--text-muted); border: 1px dashed rgba(148, 163, 184, 0.45); font-size: 11px;">Unassigned Default Preset</span>';
          } else if (isSystem) {
            roleTypeBadge = '<span class="badge badge-primary" style="margin-top: 4px;">System Role</span>';
          } else {
            roleTypeBadge = '<span class="badge badge-secondary" style="margin-top: 4px;">Custom Role</span>';
          }

          tr.innerHTML = `
            <td>
              <div style="font-weight: 700; color: var(--text-color);">${escapeHtml(role.name)}</div>
              ${roleTypeBadge}
            </td>
            <td style="color: var(--text-muted); max-width: 220px; font-size: 12px;">${escapeHtml(role.description || '-')}</td>
            <td>${assignedUsersHtml}</td>
            <td>
              <span class="badge ${isActive ? 'badge-success' : 'badge-danger'}">
                ${isActive ? 'Active' : 'Disabled'}
              </span>
            </td>
            <td>${chipsHtml}</td>
            <td style="text-align: right;">
              <div class="action-btn-group" style="justify-content: flex-end;">
                <button class="btn-icon-sm" title="Edit Role & Privileges" onclick="openEditRole(${role.id})">
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                    <path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/>
                  </svg>
                </button>
                ${!isSystem ? `
                  <button class="btn-icon-sm btn-icon-danger" title="Delete Role" onclick="deleteRole(${role.id}, '${escapeHtml(role.name)}')">
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                      <polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>
                    </svg>
                  </button>
                ` : ''}
              </div>
            </td>
          `;
          tbody.appendChild(tr);
        });
      } catch (e) {
        console.error('Failed to load roles:', e);
      }
    }

    // Role Edit & Create Handlers
    function populatePrivCheckboxes(containerId, privValues = {}) {
      const container = document.getElementById(containerId);
      container.innerHTML = '';
      CORE_PRIVILEGES_META.forEach(p => {
        const isChecked = Boolean(privValues[p.key] !== undefined ? privValues[p.key] : true);
        const item = document.createElement('label');
        item.className = 'priv-check-item';
        item.innerHTML = `
          <input type="checkbox" name="${p.key}" ${isChecked ? 'checked' : ''}>
          <div>
            <div class="priv-check-title">${p.label}</div>
            <div class="priv-check-desc">${p.desc}</div>
          </div>
        `;
        container.appendChild(item);
      });
    }

    document.getElementById('openCreateRoleModalBtn').addEventListener('click', () => {
      populatePrivCheckboxes('newRolePrivGrid');
      openModal('createRoleModal');
    });

    document.getElementById('createRoleForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const name = document.getElementById('newRoleName').value.trim();
      const desc = document.getElementById('newRoleDesc').value.trim();
      const privs = {};
      document.querySelectorAll('#newRolePrivGrid input').forEach(input => {
        privs[input.name] = input.checked;
      });

      try {
        const res = await fetch(`${BASE_PATH}/api/admin/roles`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ name, description: desc, privileges: privs })
        });
        const data = await res.json();
        if (res.ok) {
          showToast(`Role '${name}' created successfully.`);
          closeModal('createRoleModal');
          loadRoles();
          loadMetrics();
        } else {
          showToast(data.detail || 'Failed to create role', 'error');
        }
      } catch (err) {
        showToast('Network error creating role', 'error');
      }
    });

    async function openEditRole(roleId) {
      const role = appRoles.find(r => r.id === roleId);
      if (!role) return;
      document.getElementById('editRoleId').value = role.id;
      document.getElementById('editRoleName').value = role.name;
      document.getElementById('editRoleDesc').value = role.description || '';
      document.getElementById('editRoleActive').value = role.is_active ? "1" : "0";

      // If system role, make name readonly
      document.getElementById('editRoleName').readOnly = Boolean(role.is_system);

      populatePrivCheckboxes('editRolePrivGrid', role.privileges || {});
      openModal('editRoleModal');
    }

    document.getElementById('editRoleForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const roleId = document.getElementById('editRoleId').value;
      const name = document.getElementById('editRoleName').value.trim();
      const desc = document.getElementById('editRoleDesc').value.trim();
      const isActive = document.getElementById('editRoleActive').value === "1";
      const privs = {};
      document.querySelectorAll('#editRolePrivGrid input').forEach(input => {
        privs[input.name] = input.checked;
      });

      try {
        const res = await fetch(`${BASE_PATH}/api/admin/roles/${roleId}`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ name, description: desc, is_active: isActive, privileges: privs })
        });
        const data = await res.json();
        if (res.ok) {
          showToast(`Role '${name}' updated.`);
          closeModal('editRoleModal');
          loadRoles();
          loadUsers();
          loadMetrics();
        } else {
          showToast(data.detail || 'Failed to update role', 'error');
        }
      } catch (err) {
        showToast('Network error updating role', 'error');
      }
    });

    async function deleteRole(roleId, name) {
      if (!confirm(`Are you sure you want to delete role '${name}'? This cannot be undone.`)) return;
      try {
        const res = await fetch(`${BASE_PATH}/api/admin/roles/${roleId}`, { method: 'DELETE' });
        const data = await res.json();
        if (res.ok) {
          showToast(`Role '${name}' deleted.`);
          loadRoles();
          loadMetrics();
        } else {
          showToast(data.detail || 'Could not delete role', 'error');
        }
      } catch (err) {
        showToast('Error deleting role', 'error');
      }
    }

    // Helper to safely escape HTML
    function escapeHtml(str) {
      if (str === null || str === undefined) return '';
      return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
    }

    let activeSelectedUserClaims = null;

    function openClaimsModal(username) {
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

      activeSelectedUserClaims = user.token_props || {};
      const resolvedUsername = user.preferred_username || user.username;
      document.getElementById('claimsModalTitle').textContent = `SSO Claims: @${resolvedUsername}`;
      document.getElementById('claimsModalSubtitle').textContent = `Role: ${user.role_name || 'Default Role'} | ${user.display_name || user.username}`;

      const wrap = document.getElementById('claimsModalTableWrap');
      const rawEl = document.getElementById('claimsModalRawJson');
      rawEl.textContent = JSON.stringify(activeSelectedUserClaims, null, 2);

      const props = Object.entries(activeSelectedUserClaims);
      if (props.length === 0) {
        wrap.innerHTML = `<div style="padding: 24px; text-align: center; color: var(--text-muted); font-size: 13px;">No decoded SSO token claims recorded for this user (user registered manually or without JWT).</div>`;
      } else {
        const highlightedFields = [
          { label: 'Username', val: user.preferred_username || activeSelectedUserClaims.preferred_username || user.username },
          { label: 'Token Role', val: user.token_role || activeSelectedUserClaims.role || activeSelectedUserClaims.userRole || '-' },
          { label: 'Department', val: user.department || activeSelectedUserClaims.department || activeSelectedUserClaims.dept_id || activeSelectedUserClaims.deptId || '-' },
          { label: 'CFMS ID', val: user.cfms_id || activeSelectedUserClaims.cfms_id || '-' }
        ];

        let highlightHtml = `<div style="background: var(--surface-card); border: 1px solid var(--border-color); border-radius: 8px; padding: 12px 14px; margin-bottom: 14px; display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 10px;">`;
        highlightedFields.forEach(hf => {
          highlightHtml += `
            <div>
              <div style="font-size: 10px; color: var(--text-muted); text-transform: uppercase; font-weight: 700; letter-spacing: 0.5px;">${hf.label}</div>
              <div style="font-weight: 700; color: var(--ap-gold-accent); font-family: monospace; font-size: 13px; margin-top: 2px;">${escapeHtml(hf.val)}</div>
            </div>
          `;
        });
        highlightHtml += `</div>`;

        let tableHtml = highlightHtml + `<table style="width: 100%; border-collapse: collapse; font-size: 12.5px;">
          <thead>
            <tr style="background: var(--surface-card);">
              <th style="padding: 10px 14px; text-align: left; border-bottom: 1px solid var(--border-color); color: var(--text-muted); width: 35%;">Property (Claim)</th>
              <th style="padding: 10px 14px; text-align: left; border-bottom: 1px solid var(--border-color); color: var(--text-muted);">Decoded Value</th>
            </tr>
          </thead>
          <tbody>`;

        props.forEach(([k, v]) => {
          let valDisplay = typeof v === 'object' && v !== null ? JSON.stringify(v) : String(v);
          let extraInfo = '';
          if (k === 'exp' && typeof v === 'number') {
            try {
              const expDate = new Date(v * 1000);
              extraInfo = ` <span style="font-size: 11px; color: var(--text-muted);">(${expDate.toLocaleString()})</span>`;
            } catch (e) {}
          }
          tableHtml += `
            <tr style="border-bottom: 1px solid var(--border-color);">
              <td style="padding: 9px 14px; font-weight: 600; color: var(--ap-gold-accent); font-family: monospace;">${escapeHtml(k)}</td>
              <td style="padding: 9px 14px; color: var(--text-color); font-family: monospace; word-break: break-all;">
                ${escapeHtml(valDisplay)}${extraInfo}
              </td>
            </tr>
          `;
        });

        tableHtml += `</tbody></table>`;
        wrap.innerHTML = tableHtml;
      }

      openModal('userClaimsModal');
    }

    function copyClaimsJson() {
      if (!activeSelectedUserClaims) return;
      navigator.clipboard.writeText(JSON.stringify(activeSelectedUserClaims, null, 2)).then(() => {
        const btnText = document.getElementById('copyClaimsBtnText');
        const oldText = btnText.textContent;
        btnText.textContent = 'Copied!';
        setTimeout(() => { btnText.textContent = oldText; }, 2000);
        showToast('Decoded SSO token JSON copied to clipboard');
      }).catch(() => {
        showToast('Failed to copy to clipboard', 'error');
      });
    }