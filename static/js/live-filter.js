// Generic live-filter/search wiring, reused by every filtered list page in
// the project. Mark a <form> with data-live-filter="<results-container-id>"
// and it automatically: debounces text/search inputs (350ms), refreshes
// immediately on select/date change, fetches the current page's own filter
// endpoint via AJAX (no reload), swaps the results container's HTML, keeps
// the URL in sync (shareable/back-button-friendly) via history.replaceState,
// and re-initializes any Lucide icons in the freshly-injected HTML.
//
// The server side just needs to detect the AJAX request (X-Requested-With
// header or ?ajax=1) and return {"html": "<rendered results partial>"}
// instead of the full page.
(function () {
    function wireForm(form) {
        var resultsId = form.getAttribute('data-live-filter');
        var resultsEl = document.getElementById(resultsId);
        if (!resultsEl) return;

        var debounceTimer = null;
        var actionUrl = form.getAttribute('action') || window.location.pathname;

        function fetchAndSwap(url, pushUrl) {
            fetch(url, {
                headers: { 'X-Requested-With': 'XMLHttpRequest' },
                credentials: 'same-origin',
            })
                .then(function (res) { return res.json(); })
                .then(function (data) {
                    resultsEl.innerHTML = data.html;
                    if (window.lucide) window.lucide.createIcons();
                    if (pushUrl) window.history.replaceState({}, '', pushUrl);
                })
                .catch(function (err) { console.error('Live filter fetch failed', err); });
        }

        function submitLive() {
            var params = new URLSearchParams(new FormData(form));
            var shareUrl = actionUrl + (params.toString() ? '?' + params.toString() : '');
            params.set('ajax', '1');
            fetchAndSwap(actionUrl + '?' + params.toString(), shareUrl);
        }

        form.querySelectorAll('input[type="text"], input[type="search"]').forEach(function (input) {
            input.addEventListener('input', function () {
                clearTimeout(debounceTimer);
                debounceTimer = setTimeout(submitLive, 350);
            });
        });

        form.querySelectorAll('select, input[type="date"]').forEach(function (input) {
            input.addEventListener('change', function () {
                clearTimeout(debounceTimer);
                submitLive();
            });
        });

        form.addEventListener('submit', function (e) {
            e.preventDefault();
            clearTimeout(debounceTimer);
            submitLive();
        });

        form.querySelectorAll('[data-live-clear]').forEach(function (link) {
            link.addEventListener('click', function (e) {
                e.preventDefault();
                form.querySelectorAll('input[type="text"], input[type="search"], input[type="date"]').forEach(function (i) { i.value = ''; });
                form.querySelectorAll('select').forEach(function (s) { s.selectedIndex = 0; });
                clearTimeout(debounceTimer);
                submitLive();
            });
        });

        // Pagination links rendered inside the results partial (?page=N&...)
        // get intercepted so paging stays live too, instead of reloading.
        resultsEl.addEventListener('click', function (e) {
            var link = e.target.closest('a[data-page-link]');
            if (!link) return;
            e.preventDefault();
            var href = link.getAttribute('href');
            var sep = href.indexOf('?') === -1 ? '?' : '&';
            fetchAndSwap(href + sep + 'ajax=1', href);
        });
    }

    document.querySelectorAll('form[data-live-filter]').forEach(wireForm);
})();
