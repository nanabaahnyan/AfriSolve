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
        };
    }

    Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
    Chart.defaults.color = palette().text;

    let charts = {};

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

    function renderCharts(data) {
        const p = palette();
        destroyAll();

        const growth = formatSeries(data.user_growth);
        charts.userGrowth = new Chart(document.getElementById('chart-user-growth'), {
            type: 'line',
            data: {
                labels: growth.labels,
                datasets: [{
                    label: 'New Users', data: growth.data,
                    borderColor: p.primary, backgroundColor: p.primary + '33',
                    fill: true, tension: 0.3, pointRadius: 2,
                }],
            },
            options: chartOptions(p, { beginAtZero: true }),
        });

        const posted = formatSeries(data.problems_posted);
        const resolved = formatSeries(data.problems_resolved);
        const allLabels = posted.labels.length >= resolved.labels.length ? posted.labels : resolved.labels;
        charts.problems = new Chart(document.getElementById('chart-problems'), {
            type: 'bar',
            data: {
                labels: allLabels,
                datasets: [
                    { label: 'Posted', data: posted.data, backgroundColor: p.info },
                    { label: 'Resolved', data: resolved.data, backgroundColor: p.success },
                ],
            },
            options: chartOptions(p, { beginAtZero: true }),
        });

        charts.escrow = new Chart(document.getElementById('chart-escrow'), {
            type: 'doughnut',
            data: {
                labels: ['Funded', 'Released', 'Awaiting Top-Up (count)'],
                datasets: [{
                    data: [data.escrow_volume.funded, data.escrow_volume.released, data.escrow_volume.pending_topup_count],
                    backgroundColor: [p.info, p.success, p.warning],
                    borderColor: cssVar('--card-bg') || '#fff',
                    borderWidth: 2,
                }],
            },
            options: { plugins: { legend: { position: 'bottom', labels: { color: p.text } } }, maintainAspectRatio: false },
        });

        const teams = formatSeries(data.team_formation);
        charts.teams = new Chart(document.getElementById('chart-teams'), {
            type: 'bar',
            data: {
                labels: teams.labels,
                datasets: [{ label: 'Teams Created', data: teams.data, backgroundColor: p.accent }],
            },
            options: chartOptions(p, { beginAtZero: true }),
        });

        charts.verification = new Chart(document.getElementById('chart-verification'), {
            type: 'doughnut',
            data: {
                labels: ['Verified', 'Unverified'],
                datasets: [{
                    data: [data.verification_breakdown.verified, data.verification_breakdown.unverified],
                    backgroundColor: [p.success, p.warning],
                    borderColor: cssVar('--card-bg') || '#fff',
                    borderWidth: 2,
                }],
            },
            options: { plugins: { legend: { position: 'bottom', labels: { color: p.text } } }, maintainAspectRatio: false },
        });

        // Live summary cards
        const s = data.summary;
        const setText = (id, val) => { const el = document.getElementById(id); if (el) el.textContent = val; };
        setText('analytics-total-users', s.total_users);
        setText('analytics-total-problems', s.total_problems);
        setText('analytics-total-teams', s.total_teams);
        setText('analytics-active-escrows', s.active_escrows);
        setText('analytics-completed-problems', s.completed_problems);
        setText('analytics-completion-rate', s.completion_rate + '%');
        setText('analytics-active-developers', s.active_developers_count);
        setText('analytics-unverified-users', s.unverified_users_count);
    }

    function chartOptions(p, scaleExtra) {
        return {
            maintainAspectRatio: false,
            plugins: { legend: { labels: { color: p.text } } },
            scales: {
                x: { ticks: { color: p.text }, grid: { color: p.grid } },
                y: Object.assign({ ticks: { color: p.text }, grid: { color: p.grid } }, scaleExtra || {}),
            },
        };
    }

    function fetchAndRender(range) {
        fetch(`/problems/admin/analytics/?range=${encodeURIComponent(range)}`, { credentials: 'same-origin' })
            .then(res => res.json())
            .then(renderCharts)
            .catch(err => console.error('Analytics fetch failed', err));
    }

    const rangeSelect = document.getElementById('analytics-range');
    if (rangeSelect) {
        rangeSelect.addEventListener('change', () => fetchAndRender(rangeSelect.value));
    }

    fetchAndRender(rangeSelect ? rangeSelect.value : '30d');
})();
