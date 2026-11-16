
    // ══════════════════════════════════════════════════════════════════════════
    // INITIAL LOAD & BOOTSTRAP DISPATCHER
    // ══════════════════════════════════════════════════════════════════════════

    document.addEventListener('DOMContentLoaded', () => {
      // Always load metrics for top status cards
      loadMetrics();

      // Read target page and action from backend injection or URL query params
      const urlParams = new URLSearchParams(window.location.search);
      const initialPage = urlParams.get('page') || window.__ACTIVE_PAGE__ || 'queries';
      const initialAction = urlParams.get('action') || window.__ACTIVE_ACTION__ || null;

      // Switch to active page and trigger initial data load
      switchTab(initialPage, false, initialAction);
    });
