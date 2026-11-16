// LIVE SYSTEM LOGS CONSOLE MANAGER
    // ══════════════════════════════════════════════════════════════════════════

    let logsIntervalId = null;
    let logsStreamPaused = false;
    let selectedLogLevel = 'ALL';
    let rawLogsBuffer = [];

    async function fetchLogs() {
      if (logsStreamPaused) return;
      try {
        const res = await fetch(`${BASE_PATH}/api/admin/logs?limit=300&level=${selectedLogLevel}`);
        if (!res.ok) return;
        const data = await res.json();
        rawLogsBuffer = data.logs || [];
        renderLogsConsole();
      } catch (err) {
        console.error('Error fetching system logs:', err);
      }
    }

    function renderLogsConsole() {
      const consoleWindow = document.getElementById('logsConsoleWindow');
      if (!consoleWindow) return;

      const searchTerm = (document.getElementById('logSearchInput')?.value || '').toLowerCase().trim();
      const filtered = rawLogsBuffer.filter(entry => {
        if (searchTerm && !(entry.message || '').toLowerCase().includes(searchTerm)) {
          return false;
        }
        if (selectedLogLevel !== 'ALL' && (entry.level || '').toUpperCase() !== selectedLogLevel) {
          return false;
        }
        return true;
      });

      if (filtered.length === 0) {
        consoleWindow.innerHTML = '<div style="color: #64748b; padding: 20px; text-align: center;">No log records matching current filter.</div>';
        return;
      }

      consoleWindow.innerHTML = filtered.map(item => {
        const time = item.timestamp || item.time || new Date().toISOString().substring(11, 19);
        const level = (item.level || 'INFO').toUpperCase();
        return `
          <div class="log-line">
            <span class="log-time">[${escapeHtml(time)}]</span>
            <span class="log-badge-${level}">[${escapeHtml(level)}]</span>
            <span class="log-msg">${escapeHtml(item.message || '')}</span>
          </div>
        `;
      }).join('');

      const autoScroll = document.getElementById('logAutoScrollCheck')?.checked;
      if (autoScroll) {
        consoleWindow.scrollTop = consoleWindow.scrollHeight;
      }
    }

    function startLogsStream() {
      fetchLogs();
      if (!logsIntervalId) {
        logsIntervalId = setInterval(fetchLogs, 3000);
      }
    }

    // Toggle Pause / Resume
    document.getElementById('toggleLogsPauseBtn')?.addEventListener('click', () => {
      logsStreamPaused = !logsStreamPaused;
      const label = document.getElementById('pauseBtnLabel');
      const indicator = document.getElementById('logStreamIndicator');
      const statusText = document.getElementById('logStreamStatusText');
      if (logsStreamPaused) {
        if (label) label.textContent = 'Resume';
        if (statusText) statusText.textContent = 'Paused';
        if (indicator) indicator.style.background = '#f59e0b';
        showToast('Log stream paused');
      } else {
        if (label) label.textContent = 'Pause';
        if (statusText) statusText.textContent = 'Live Feed Active';
        if (indicator) indicator.style.background = '#10b981';
        showToast('Log stream resumed');
        fetchLogs();
      }
    });

    // Clear Logs Button
    document.getElementById('clearLogsBtn')?.addEventListener('click', () => {
      rawLogsBuffer = [];
      const consoleWindow = document.getElementById('logsConsoleWindow');
      if (consoleWindow) {
        consoleWindow.innerHTML = '<div style="color: #64748b; padding: 20px; text-align: center;">Console cleared. Waiting for new log messages...</div>';
      }
      showToast('Console view cleared');
    });

    // Export Logs to Text File
    document.getElementById('exportLogsBtn')?.addEventListener('click', () => {
      const lines = rawLogsBuffer.map(item => `[${item.timestamp || item.time || ''}] [${item.level || 'INFO'}] ${item.message || ''}`);
      const blob = new Blob([lines.join('\n')], { type: 'text/plain;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `citizen360_system_logs_${Date.now()}.txt`;
      a.click();
      URL.revokeObjectURL(url);
      showToast('System logs exported successfully');
    });

    // Level Filter Buttons
    document.querySelectorAll('.log-level-filter-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        document.querySelectorAll('.log-level-filter-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        selectedLogLevel = btn.getAttribute('data-level');
        fetchLogs();
      });
    });

    // Live Search Filter on Logs
    document.getElementById('logSearchInput')?.addEventListener('input', () => {
      renderLogsConsole();
    });