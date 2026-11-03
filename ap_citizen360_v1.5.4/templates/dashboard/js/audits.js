// Render Audit Logs
    async function loadAudits() {
      try {
        const res = await fetch(`${BASE_PATH}/api/admin/audit-logs?limit=50`);
        const logs = await res.json();
        appAudits = logs;
        const tbody = document.getElementById('auditTableBody');
        tbody.innerHTML = '';

        logs.forEach(log => {
          const tr = document.createElement('tr');
          tr.innerHTML = `
            <td style="color: var(--text-muted); font-size: 11.5px; font-family: monospace;">${log.timestamp.replace('T', ' ').substring(0, 19)}</td>
            <td><span class="badge badge-secondary">${log.admin_username}</span></td>
            <td><strong style="color: var(--ap-gold-accent);">${log.action}</strong></td>
            <td><span class="badge badge-secondary">${log.target_type}: ${log.target_id || '-'}</span></td>
            <td style="color: var(--text-muted); font-size: 12px;">${log.details || '-'}</td>
          `;
          tbody.appendChild(tr);
        });
      } catch (e) {
        console.error('Failed to load audits:', e);
      }
    }

    // Export Audits CSV
    document.getElementById('exportAuditCsvBtn').addEventListener('click', () => {
      if (!appAudits || !appAudits.length) { showToast('No audit logs to export', 'warning'); return; }
      let csv = "Timestamp,Admin,Action,TargetType,TargetID,Details\n";
      appAudits.forEach(l => {
        csv += `"${l.timestamp}","${l.admin_username}","${l.action}","${l.target_type}","${l.target_id}","${(l.details || '').replace(/"/g, '""')}"\n`;
      });
      const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `ap_citizen360_rbac_audit_${new Date().toISOString().substring(0, 10)}.csv`;
      a.click();
    });