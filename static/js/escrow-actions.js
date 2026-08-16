// Shared escrow action handlers (accept terms, digitally agree, pay via
// Paystack Inline) — used on both the project chat page and the poster's
// "Fund My Projects" page so the payment flow is defined in exactly one
// place. Expects three globals to be set by the including page before this
// script runs: CSRF (csrf token string), PAYSTACK_PUBLIC_KEY, and a
// showToast(text, tag) function (already provided globally by base.html).

async function handleAcceptEscrow(escrowId, onDone) {
  if (!confirm('Accept the escrow terms?')) return;
  const res = await fetch(`/api/problems/escrow/${escrowId}/accept/`, {
    method: 'PATCH', headers: { 'X-CSRFToken': CSRF }, credentials: 'same-origin'
  });
  if (res.ok) { if (onDone) onDone(); else location.reload(); }
  else showToast('Failed to accept escrow.', 'error');
}

async function handleAgreeEscrow(escrowId, checkbox, onDone) {
  if (!checkbox.checked) return;
  const res = await fetch(`/api/problems/escrow/${escrowId}/agree/`, {
    method: 'PATCH', headers: { 'X-CSRFToken': CSRF }, credentials: 'same-origin'
  });
  if (res.ok) { if (onDone) onDone(); else location.reload(); }
  else { showToast('Failed to record agreement.', 'error'); checkbox.checked = false; }
}

// Item 4: only the poster ever pays — either the initial deposit (70%/100%)
// or a top-up of the remaining balance. `txType` is 'deposit' or 'topup'.
function handlePaystackPayment(txType, escrowId, amount) {
  if (typeof PaystackPop !== 'undefined') {
    openPaystack(txType, escrowId, amount);
    return;
  }

  showToast('Loading payment gateway…', 'info');

  // A blocked/failed load here (ad-blockers and privacy extensions commonly
  // block payment-gateway scripts by pattern) must never fail silently —
  // the click has to always produce visible feedback one way or the other.
  let settled = false;
  const finish = (fn) => { if (!settled) { settled = true; fn(); } };
  const failLoad = () => finish(() => showToast(
    'Could not load the Paystack payment gateway. If you use an ad-blocker or ' +
    'privacy extension, please disable it for this site and try again.', 'error',
  ));

  const timeoutId = setTimeout(failLoad, 8000);

  const s = document.createElement('script');
  s.src = 'https://js.paystack.co/v1/inline.js';
  s.onload = () => {
    clearTimeout(timeoutId);
    finish(() => {
      if (typeof PaystackPop === 'undefined') {
        failLoad();
      } else {
        openPaystack(txType, escrowId, amount);
      }
    });
  };
  s.onerror = () => { clearTimeout(timeoutId); failLoad(); };
  document.body.appendChild(s);
}

function openPaystack(txType, escrowId, amount) {
  try {
    const handler = PaystackPop.setup({
      key: PAYSTACK_PUBLIC_KEY,
      email: CURRENT_USER_EMAIL,
      amount: Math.round(parseFloat(amount) * 100),
      currency: 'GHS',
      // Structured so the Paystack webhook (NFR-06) can identify which escrow/
      // transaction type a charge.success event belongs to, since we don't
      // call Initialize Transaction server-side.
      ref: `escrow_${escrowId}_${txType}_${Date.now()}_${CURRENT_USER_ID}`,
      // Must be a plain (non-async) function — Paystack's own client-side
      // validator checks Object.prototype.toString.call(fn) === "[object
      // Function]", which is false for async functions (they report as
      // "[object AsyncFunction]"), so an async callback here gets rejected
      // with "attribute callback must be a valid function" before the
      // payment window ever opens.
      callback: function (response) {
        fetch(`/api/problems/escrow/${escrowId}/verify/`, {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json', 'X-CSRFToken': CSRF },
          credentials: 'same-origin',
          body: JSON.stringify({ reference: response.reference }),
        }).then(function (res) {
          if (res.ok) { showToast('Payment verified!', 'success'); setTimeout(() => location.reload(), 1200); }
          else showToast('Verification failed. Contact admin.', 'error');
        }).catch(function () {
          showToast('Verification failed. Contact admin.', 'error');
        });
      },
      onClose: () => showToast('Payment cancelled.', 'info'),
    });
    handler.openIframe();
  } catch (err) {
    const detail = (err && err.message) ? err.message : String(err);
    showToast(`Could not open the payment window: ${detail}`, 'error');
    console.error('Paystack setup/open failed:', err);
  }
}
