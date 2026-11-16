// Render Universal Controls Tab
    async function loadUniversalControls() {
      try {
        const res = await fetch(`${BASE_PATH}/api/admin/universal`);
        const controls = await res.json();
        appUniversalControls = controls;
        const grid = document.getElementById('universalGrid');
        grid.innerHTML = '';

        controls.forEach(ctrl => {
          const isEnabled = Boolean(ctrl.is_enabled);
          const card = document.createElement('div');
          card.className = `universal-card ${isEnabled ? 'active-state' : 'disabled-state'}`;
          card.innerHTML = `
            <div>
              <div class="univ-top">
                <span class="univ-badge">${ctrl.category}</span>
                <label class="switch">
                  <input type="checkbox" ${isEnabled ? 'checked' : ''} onchange="toggleUniversal('${ctrl.privilege_key}', this.checked)">
                  <span class="slider"></span>
                </label>
              </div>
              <h3 class="univ-title">${ctrl.name}</h3>
              <p class="univ-desc">${ctrl.description}</p>
            </div>
            <div class="univ-footer">
              <div class="state-indicator ${isEnabled ? 'active' : 'disabled'}">
                <span class="status-dot" style="background: ${isEnabled ? 'var(--emerald-success)' : 'var(--danger-color)'}; box-shadow: 0 0 8px ${isEnabled ? 'var(--emerald-success)' : 'var(--danger-color)'};"></span>
                <span>${isEnabled ? 'ACTIVE WORLDWIDE' : 'RESTRICTED (KILL-SWITCH)'}</span>
              </div>
              <span style="font-size: 11px; color: var(--text-muted);">Updated by ${ctrl.updated_by || 'admin'}</span>
            </div>
          `;
          grid.appendChild(card);
        });
      } catch (e) {
        console.error('Failed to load universal controls:', e);
      }
    }

    async function toggleUniversal(key, enabled) {
      try {
        const res = await fetch(`${BASE_PATH}/api/admin/universal/toggle`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ privilege_key: key, is_enabled: enabled })
        });
        const data = await res.json();
        if (res.ok) {
          showToast(`Universal Control '${key}' set to ${enabled ? 'Enabled' : 'Restricted'}.`);
          loadUniversalControls();
          loadMetrics();
          loadUsers();
        } else {
          showToast(data.detail || 'Failed to update control', 'error');
          loadUniversalControls();
        }
      } catch (e) {
        showToast('Network error updating control', 'error');
        loadUniversalControls();
      }
    }