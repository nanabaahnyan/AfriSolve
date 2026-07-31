// Quick onboarding tour for the Developer and Poster dashboards, shown once
// to new users only. Each step is authored directly in the dashboard
// template as a <span class="tour-tip" data-tour-step="N" hidden> living
// inside the element it explains (that element carries data-tour-anchor).
// This script just walks the spans in order, highlighting + positioning a
// tooltip against each step's anchor, with Next/Skip controls. Finishing or
// skipping marks the tour seen server-side so it never shows again.
(function () {
    if (!window.SHOW_DASHBOARD_TOUR) return;

    const steps = Array.from(document.querySelectorAll('.tour-tip'))
        .sort((a, b) => (+a.dataset.tourStep) - (+b.dataset.tourStep));
    if (!steps.length) return;

    let current = 0;
    let overlay = null;
    let tooltip = null;

    function markComplete() {
        fetch('/users/tour/complete/', {
            method: 'POST',
            headers: { 'X-CSRFToken': window.CSRF_TOKEN || '' },
            credentials: 'same-origin',
        }).catch(function () {});
    }

    function clearHighlight() {
        document.querySelectorAll('.tour-highlight-active').forEach(function (el) {
            el.classList.remove('tour-highlight-active');
        });
    }

    function endTour() {
        clearHighlight();
        if (overlay) overlay.remove();
        if (tooltip) tooltip.remove();
        markComplete();
    }

    function positionTooltip(anchor) {
        const rect = anchor.getBoundingClientRect();
        const tipRect = tooltip.getBoundingClientRect();

        let top = window.scrollY + rect.bottom + 14;
        if (rect.bottom + tipRect.height + 20 > window.innerHeight) {
            top = window.scrollY + rect.top - tipRect.height - 14;
        }
        let left = window.scrollX + rect.left;
        left = Math.min(left, window.scrollX + window.innerWidth - tipRect.width - 16);
        left = Math.max(window.scrollX + 16, left);

        tooltip.style.top = top + 'px';
        tooltip.style.left = left + 'px';
    }

    function showStep(i) {
        clearHighlight();
        const stepEl = steps[i];
        const anchor = stepEl.closest('[data-tour-anchor]') || stepEl.parentElement;

        anchor.classList.add('tour-highlight-active');
        anchor.scrollIntoView({ behavior: 'smooth', block: 'center' });

        tooltip.querySelector('.tour-tooltip-progress').textContent = 'Step ' + (i + 1) + ' of ' + steps.length;
        tooltip.querySelector('.tour-tooltip-text').innerHTML = stepEl.innerHTML;
        tooltip.querySelector('.tour-next-btn').textContent = (i === steps.length - 1) ? 'Finish' : 'Next';

        // scrollIntoView is smooth/async — reposition once it's settled.
        setTimeout(function () { positionTooltip(anchor); }, 260);
    }

    function nextStep() {
        current++;
        if (current >= steps.length) {
            endTour();
            return;
        }
        showStep(current);
    }

    function buildUI() {
        overlay = document.createElement('div');
        overlay.className = 'tour-overlay';

        tooltip = document.createElement('div');
        tooltip.className = 'tour-tooltip';
        tooltip.innerHTML =
            '<div class="tour-tooltip-progress"></div>' +
            '<div class="tour-tooltip-text"></div>' +
            '<div class="tour-tooltip-actions">' +
            '<button type="button" class="btn btn-secondary tour-skip-btn">Skip</button>' +
            '<button type="button" class="btn btn-primary tour-next-btn">Next</button>' +
            '</div>';

        document.body.appendChild(overlay);
        document.body.appendChild(tooltip);

        tooltip.querySelector('.tour-skip-btn').addEventListener('click', endTour);
        tooltip.querySelector('.tour-next-btn').addEventListener('click', nextStep);
    }

    document.addEventListener('DOMContentLoaded', function () {
        buildUI();
        showStep(0);
    });
})();
