// Query Cache Governance & Operations
    async function loadCacheStatus() {
      try {
        const res = await fetch(`${BASE_PATH}/api/admin/cache/status`);
        if (!res.ok) return;
        const data = await res.json();

        const isEnabled = Boolean(data.cache_hit_enabled);
        const toggle = document.getElementById('cacheHitToggleInput');
        if (toggle) toggle.checked = isEnabled;

        const statusText = document.getElementById('cacheHitStatusText');
        if (statusText) {
          statusText.textContent = isEnabled ? 'Active (Cache Hits Enabled)' : 'Force Miss (Cache Turned OFF)';
          statusText.style.color = isEnabled ? 'var(--emerald-success)' : 'var(--danger-color)';
        }

        const totalQ = document.getElementById('cacheTotalQueries');
        if (totalQ) totalQ.textContent = data.total_cached_queries ?? 0;

        const badge = document.getElementById('cacheStateBadge');
        if (badge) {
          badge.textContent = isEnabled ? 'HIT ENABLED' : 'FORCE MISS';
          badge.style.color = isEnabled ? 'var(--emerald-success)' : 'var(--danger-color)';
        }

        const subtext = document.getElementById('cacheStateSubtext');
        if (subtext) {
          subtext.textContent = isEnabled ? 'Immediate bypass active' : 'All queries generate SQL';
        }

        const semThresh = document.getElementById('cacheSemanticThreshold');
        if (semThresh) semThresh.textContent = data.semantic_threshold ?? '0.96';

        const backend = document.getElementById('cacheBackendStatus');
        if (backend) {
          const v = data.valkey_connected ? 'Valkey: OK' : 'Valkey: OFF';
          const m = data.milvus_connected ? 'Milvus: OK' : 'Milvus: OFF';
          backend.textContent = `${v} | ${m}`;
          backend.style.color = data.valkey_connected ? 'var(--emerald-success)' : 'var(--text-muted)';
        }
      } catch (e) {
        console.error('Failed to load cache status:', e);
      }
    }

    async function toggleCacheHit(enabled) {
      try {
        const res = await fetch(`${BASE_PATH}/api/admin/cache/toggle`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ is_enabled: enabled })
        });
        const data = await res.json();
        if (res.ok) {
          showToast(`Cache Hit set to ${enabled ? 'ENABLED' : 'FORCE MISS (Turned OFF)'}.`);
          loadCacheStatus();
        } else {
          showToast(data.detail || 'Failed to toggle cache hit', 'error');
          loadCacheStatus();
        }
      } catch (e) {
        showToast('Network error updating cache hit setting', 'error');
        loadCacheStatus();
      }
    }

    async function backupCache() {
      try {
        showToast('Preparing query cache backup...');
        window.location.href = `${BASE_PATH}/api/admin/cache/backup`;
      } catch (e) {
        showToast('Failed to download cache backup', 'error');
      }
    }

    function triggerImportCache() {
      const input = document.getElementById('cacheImportFileInput');
      if (input) {
        input.value = '';
        input.click();
      }
    }

    async function handleCacheFileImport(event) {
      const file = event.target.files && event.target.files[0];
      if (!file) return;

      const formData = new FormData();
      formData.append('file', file);

      try {
        showToast('Importing query cache backup...');
        const res = await fetch(`${BASE_PATH}/api/admin/cache/import`, {
          method: 'POST',
          body: formData
        });
        const data = await res.json();
        if (res.ok) {
          showToast(`Successfully imported ${data.imported_count || 0} cache queries!`);
          loadCacheStatus();
        } else {
          showToast(data.detail || 'Failed to import cache file', 'error');
        }
      } catch (e) {
        showToast('Error uploading cache file', 'error');
      }
    }

    async function confirmDeleteCache() {
      const confirmed = window.confirm(
        'Are you sure you want to delete and clear all cached queries from Valkey and Milvus?\n\n' +
        'This will erase all cached exact queries and semantic vectors. This action cannot be undone.'
      );
      if (!confirmed) return;

      try {
        const res = await fetch(`${BASE_PATH}/api/admin/cache/delete`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' }
        });
        const data = await res.json();
        if (res.ok) {
          showToast(`Cache deleted: ${data.deleted_valkey_keys || 0} keys cleared.`);
          loadCacheStatus();
        } else {
          showToast(data.detail || 'Failed to delete cache', 'error');
        }
      } catch (e) {
        showToast('Network error clearing cache', 'error');
      }
    }


    // ══════════════════════════════════════════════════════════════════════════