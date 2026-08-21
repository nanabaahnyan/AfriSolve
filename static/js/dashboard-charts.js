// Item 7: real-time admin analytics charts. Fetches aggregated data from
// /problems/admin/analytics/ and renders it with Chart.js, themed off the
// app's own CSS custom properties so it matches light/dark mode instead of
// Chart.js defaults.
(function () {
    const root = document.getElementById('analytics-section');
    if (!root || typeof Chart === 'undefined') return;

    function cssVar(name) {
        return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    }

    function palette() {
        return {
            primary: cssVar('--primary') || '#6366f1',
            accent: cssVar('--accent') || '#7c3aed',
            success: cssVar('--success') || '#16a34a',
            warning: cssVar('--warning') || '#d97706',
            danger: cssVar('--danger') || '#dc2626',
            info: cssVar('--info') || '#0284c7',
            text: cssVar('--text-secondary') || '#555',
            grid: cssVar('--border') || '#e5e7eb',
            cardBg: cssVar('--card-bg') || '#fff',
            border: cssVar('--border') || '#e5e7eb',
        };
    }

    Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
    Chart.defaults.color = palette().text;

    let charts = {};
    let hasRenderedOnce = false;

    function destroyAll() {
        Object.values(charts).forEach(c => c && c.destroy());
        charts = {};
    }

    function formatSeries(series) {
        return {
            labels: series.map(p => new Date(p.date).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })),
            data: series.map(p => p.count),
        };
    }

    // User growth is grouped by month (see analytics_views.py) — label each
    // bar with its month name, including the year once more than one is
    // present in the series so labels stay unambiguous across a year edge.
    function formatMonthSeries(series) {
        const years = new Set(series.map(p => new Date(p.date).getFullYear()));
        const opts = years.size > 1 ? { month: 'short', year: 'numeric' } : { month: 'short' };
        return {
            labels: series.map(p => new Date(p.date).toLocaleDateString(undefined, opts)),
            data: series.map(p => p.count),
        };
    }

    function renderCharts(data) {
        const p = palette();
        destroyAll();
        hasRenderedOnce = true;

        // Summary cards first, unconditionally — a problem building any one
        // chart below must never leave these stuck on their "—" placeholder.
        const s = data.summary || {};
        const setText = (id, val) => { const el = document.getElementById(id); if (el) el.textContent = val; };
        setText('analytics-total-users', s.total_users);
        setText('analytics-total-problems', s.total_problems);
        setText('analytics-total-teams', s.total_teams);
        setText('analytics-active-escrows', s.active_escrows);
        setText('analytics-completed-problems', s.completed_problems);
        setText('analytics-completion-rate', (s.completion_rate ?? 0) + '%');
        setText('analytics-active-developers', s.active_developers_count);
        setText('analytics-unverified-users', s.unverified_users_count);

        // Each chart is built in its own try/catch — one bad chart must not
        // block the other two (or the summary cards above) from rendering.
        try {
            const growth = formatMonthSeries(data.user_growth || []);
            charts.userGrowth = new Chart(document.getElementById('chart-user-growth'), {
                type: 'bar',
                data: {
                    labels: growth.labels,
                    datasets: [{
                        label: 'New Users', data: growth.data,
                        backgroundColor: p.primary, borderRadius: 4, maxBarThickness: 40,
                    }],
                },
                options: Object.assign(chartOptions(p, { beginAtZero: true }), { plugins: { legend: { display: false }, tooltip: tooltipStyle(p) } }),
            });
        } catch (err) {
            console.error('User Growth chart failed to render', err);
        }

        try {
            const posted = formatSeries(data.problems_posted || []);
            const resolved = formatSeries(data.problems_resolved || []);
            const allLabels = posted.labels.length >= resolved.labels.length ? posted.labels : resolved.labels;
            charts.problems = new Chart(document.getElementById('chart-problems'), {
                type: 'bar',
                data: {
                    labels: allLabels,
                    datasets: [
                        { label: 'Posted', data: posted.data, backgroundColor: p.info, borderRadius: 4, maxBarThickness: 28 },
                        { label: 'Resolved', data: resolved.data, backgroundColor: p.success, borderRadius: 4, maxBarThickness: 28 },
                    ],
                },
                options: chartOptions(p, { beginAtZero: true }),
            });
        } catch (err) {
            console.error('Problems Posted vs Resolved chart failed to render', err);
        }

        try {
            // Funded vs Released are both GHS amounts (comparable units) — a
            // line chart with no area fill (just the stroke) shows a real
            // zero state (empty axes) instead of a doughnut that renders
            // nothing but its legend when every slice is 0. The top-up
            // count is a different unit (a count, not money) so it's
            // surfaced as text next to the chart title instead of being
            // mixed into the same dataset.
            const ev = data.escrow_volume || { funded: 0, released: 0, pending_topup_count: 0 };
            charts.escrow = new Chart(document.getElementById('chart-escrow'), {
                type: 'line',
                data: {
                    labels: ['Funded', 'Released'],
                    datasets: [{
                        label: 'GHS',
                        data: [ev.funded, ev.released],
                        borderColor: p.info,
                        fill: false, tension: 0.35, borderWidth: 2.5,
                        pointRadius: 3, pointHoverRadius: 6, pointBorderWidth: 2, pointHoverBorderWidth: 2,
                        pointBackgroundColor: p.info, pointBorderColor: p.cardBg,
                        pointHoverBackgroundColor: p.info, pointHoverBorderColor: p.cardBg,
                    }],
                },
                // A real zero-funded state (nothing deposited yet) draws a
                // flat line right at the bottom edge — suggestedMax keeps a
                // sliver of headroom above it so that flat line stays a
                // visible stroke instead of blending into the axis border.
                options: Object.assign(chartOptions(p, { beginAtZero: true, suggestedMax: Math.max(ev.funded, ev.released, 1) * 1.2 }), { plugins: { legend: { display: false }, tooltip: tooltipStyle(p) } }),
            });
            const pendingEl = document.getElementById('chart-escrow-pending');
            if (pendingEl) {
                const n = ev.pending_topup_count;
                pendingEl.textContent = n > 0 ? `${n} escrow${n === 1 ? '' : 's'} awaiting top-up` : '';
            }
        } catch (err) {
            console.error('Escrow Volume chart failed to render', err);
        }
    }

    function tooltipStyle(p) {
        return {
            backgroundColor: p.cardBg,
            titleColor: p.text,
            bodyColor: p.text,
            borderColor: p.border,
            borderWidth: 1,
            padding: 10,
            cornerRadius: 4,
            boxPadding: 4,
            usePointStyle: true,
            titleFont: { weight: '600' },
            displayColors: true,
        };
    }

    function chartOptions(p, scaleExtra) {
        return {
            maintainAspectRatio: false,
            interaction: { mode: 'index', intersect: false },
            animation: { duration: 650, easing: 'easeOutQuart' },
            plugins: {
                legend: {
                    labels: { color: p.text, usePointStyle: true, pointStyle: 'circle', boxWidth: 7, boxHeight: 7, padding: 16 },
                },
                tooltip: tooltipStyle(p),
            },
            scales: {
                x: {
                    ticks: { color: p.text, maxRotation: 0, autoSkip: true },
                    grid: { display: false },
                    border: { color: p.grid },
                },
                y: Object.assign({
                    ticks: { color: p.text },
                    grid: { color: p.grid, borderDash: [4, 4] },
                    border: { display: false },
                }, scaleExtra || {}),
            },
        };
    }

    let fetchInFlight = false;

    function fetchAndRender(range) {
        // A background auto-refresh tick landing while a previous fetch is
        // still in flight (e.g. a slow connection) would otherwise race two
        // renderCharts() calls against each other — skip this tick and let
        // the next interval pick it up instead of stacking requests.
        if (fetchInFlight) return;
        fetchInFlight = true;
        fetch(`/problems/admin/analytics/?range=${encodeURIComponent(range)}`, { credentials: 'same-origin' })
            .then(res => {
                if (!res.ok) throw new Error(`Analytics endpoint returned ${res.status}`);
                return res.json();
            })
            .then(renderCharts)
            .catch(err => {
                console.error('Analytics fetch failed', err);
                // Only replace the canvases with an error message on the very
                // first load, when there's nothing on screen yet. A failed
                // background auto-refresh tick must never blank out charts
                // that are already showing good data — just log it and let
                // the next interval retry; the admin keeps seeing the last
                // successfully loaded numbers instead of a jarring error.
                if (!hasRenderedOnce) {
                    root.querySelectorAll('canvas').forEach(c => {
                        const msg = document.createElement('p');
                        msg.style.cssText = 'color:var(--text-muted);font-size:0.85rem;text-align:center;padding-top:2rem;';
                        msg.textContent = 'Could not load chart data.';
                        c.replaceWith(msg);
                    });
                }
            })
            .finally(() => { fetchInFlight = false; });
    }

    const rangeSelect = document.getElementById('analytics-range');
    if (rangeSelect) {
        rangeSelect.addEventListener('change', () => fetchAndRender(rangeSelect.value));
    }

    fetchAndRender(rangeSelect ? rangeSelect.value : '30d');

    // Auto-refresh (item 7 follow-up): re-fetch on the currently selected
    // range every 30s so the dashboard reflects new signups/escrow activity/
    // completions without the admin having to reload the page. Skipped while
    // the tab isn't visible so an admin who left the dashboard open in a
    // background tab overnight doesn't generate hours of pointless polling.
    setInterval(() => {
        if (document.hidden) return;
        fetchAndRender(rangeSelect ? rangeSelect.value : '30d');
    }, 30000);
})();
