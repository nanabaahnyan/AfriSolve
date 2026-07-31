// Theme toggle script for AfriSolve
(function () {
    const theme = localStorage.getItem('theme') || 'light';
    document.documentElement.setAttribute('data-theme', theme);
})();

window.addEventListener('DOMContentLoaded', () => {
    const themeToggleBtn = document.getElementById('theme-toggle');
    if (themeToggleBtn) {
        themeToggleBtn.addEventListener('click', () => {
            const currentTheme = document.documentElement.getAttribute('data-theme');
            const newTheme = currentTheme === 'dark' ? 'light' : 'dark';
            document.documentElement.setAttribute('data-theme', newTheme);
            localStorage.setItem('theme', newTheme);
            updateToggleIcon(newTheme);
        });
    }

    function updateToggleIcon(theme) {
        // Dark theme shows a sun (click to go light); light theme shows a
        // moon (click to go dark) — Lucide icon, not emoji (item 5).
        document.querySelectorAll('.theme-toggle-icon').forEach((icon) => {
            icon.setAttribute('data-lucide', theme === 'dark' ? 'sun' : 'moon');
        });
        if (window.lucide) window.lucide.createIcons();
    }

    // Initialize toggle icon
    updateToggleIcon(document.documentElement.getAttribute('data-theme'));
});
