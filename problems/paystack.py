import requests
from django.conf import settings
import logging

logger = logging.getLogger(__name__)


class PayoutSetupError(Exception):
    """Raised for any failure setting up a developer's payout details —
    resolving an account name or creating the Paystack transfer recipient.
    Message is safe to show to the user."""
    pass

def verify_paystack_payment(reference, expected_amount_ghs):
    """
    Verifies a payment reference with Paystack.
    expected_amount_ghs is the amount in GHS/NGN. Paystack works in pesewas/kobo (cents),
    so expected_amount_ghs * 100 is checked against the Paystack API amount.
    """
    # Safe fallback secret key for developer sandbox
    secret_key = getattr(settings, 'PAYSTACK_SECRET_KEY', 'sk_test_mock_afrisolve_secret_key_9999')
    
    # 1. Developer Sandbox Mock Flow (starts with mock_ or uses mock secret key)
    if secret_key.startswith('sk_test_mock') or str(reference).startswith('mock_'):
        logger.info(f"[PAYSTACK MOCK] Simulating verification for ref: {reference}")
        return {
            'status': True,
            'amount': float(expected_amount_ghs),
            'gateway_response': 'Successful Mock Escrow Deposit',
            'channel': 'card',
            'currency': 'GHS'
        }
        
    # 2. Real Paystack API Verification
    url = f"https://api.paystack.co/transaction/verify/{reference}"
    headers = {
        "Authorization": f"Bearer {secret_key}",
        "Content-Type": "application/json",
    }
    
    try:
        response = requests.get(url, headers=headers, timeout=10)
        if response.status_code == 200:
            result = response.json()
            if result.get('status') and result.get('data'):
                data = result['data']
                paystack_status = data.get('status')
                # Amount is in pesewas (cents)
                paystack_amount = data.get('amount', 0) / 100.0 
                currency = data.get('currency', 'GHS')
                
                if paystack_status == 'success':
                    # Allow 1% leeway for floating point comparisons if needed
                    if abs(paystack_amount - float(expected_amount_ghs)) < 0.1:
                        return {
                            'status': True,
                            'amount': paystack_amount,
                            'gateway_response': data.get('gateway_response'),
                            'channel': data.get('channel'),
                            'currency': currency
                        }
                    else:
                        logger.error(f"Paystack verification failed: amount mismatch. Expected {expected_amount_ghs}, got {paystack_amount}")
                        return {
                            'status': False,
                            'message': f"Amount mismatch. Paid {paystack_amount} instead of {expected_amount_ghs}"
                        }
                else:
                    return {
                        'status': False,
                        'message': f"Transaction status was {paystack_status}"
                    }
            else:
                return {
                    'status': False,
                    'message': result.get('message', 'Failed to retrieve transaction details')
                }
        else:
            logger.error(f"Paystack returned error status: {response.status_code} for ref {reference}")
            return {
                'status': False,
                'message': f"Paystack returned status code {response.status_code}"
            }
            
    except requests.exceptions.RequestException as e:
        logger.error(f"HTTP request exception during Paystack verification: {e}")
        return {
            'status': False,
            'message': f"Connection to Paystack failed: {str(e)}"
        }


def transfer_funds(recipient_user, amount_ghs, reason):
    """Item 4: generic Paystack Transfer payout, used for milestone releases,
    forfeiture payouts, and refunds alike — the recipient/amount/reason fully
    describe the transfer, there's nothing forfeiture-specific about the API
    call itself. Mirrors verify_paystack_payment's mock/live split so this
    works out of the box in development without live Paystack credentials.
    """
    secret_key = getattr(settings, 'PAYSTACK_SECRET_KEY', 'sk_test_mock_afrisolve_secret_key_9999')

    if secret_key.startswith('sk_test_mock'):
        fake_ref = f"mock_transfer_{recipient_user.id}_{int(__import__('time').time())}"
        logger.info(f"[PAYSTACK MOCK] Simulating transfer of {amount_ghs} GHS to {recipient_user.username}: {reason}")
        return {'status': True, 'transfer_code': fake_ref, 'message': 'Mock transfer successful'}

    # Real Paystack Transfer API: create a transfer recipient then initiate the transfer.
    # NOTE: production use requires the user's actual bank/mobile-money details on file;
    # this integrates the API call shape per SRS 4.2 but the recipient-detail collection
    # step is intentionally out of scope (SRS lists automated bank verification as such).
    headers = {
        "Authorization": f"Bearer {secret_key}",
        "Content-Type": "application/json",
    }
    try:
        response = requests.post(
            "https://api.paystack.co/transfer",
            headers=headers,
            json={
                "source": "balance",
                "amount": int(float(amount_ghs) * 100),
                "recipient": getattr(recipient_user, 'paystack_recipient_code', None),
                "reason": reason,
            },
            timeout=10,
        )
        result = response.json()
        if response.status_code == 200 and result.get('status'):
            return {'status': True, 'transfer_code': result['data'].get('transfer_code'), 'message': 'Transfer initiated'}
        return {'status': False, 'message': result.get('message', 'Paystack transfer failed')}
    except requests.exceptions.RequestException as e:
        logger.error(f"HTTP request exception during Paystack transfer: {e}")
        return {'status': False, 'message': f"Connection to Paystack failed: {str(e)}"}


def list_mobile_money_providers():
    """Ghana mobile money networks Paystack supports as transfer recipients
    (MTN, Vodafone, AirtelTigo) — fetched live rather than hardcoded, since
    Paystack occasionally adds/renames providers."""
    secret_key = getattr(settings, 'PAYSTACK_SECRET_KEY', 'sk_test_mock_afrisolve_secret_key_9999')
    if secret_key.startswith('sk_test_mock'):
        return [{'name': 'MTN', 'code': 'MTN'}, {'name': 'Vodafone', 'code': 'VOD'}, {'name': 'AirtelTigo', 'code': 'ATL'}]

    try:
        response = requests.get(
            'https://api.paystack.co/bank',
            params={'country': 'ghana', 'currency': 'GHS', 'type': 'mobile_money'},
            headers={'Authorization': f'Bearer {secret_key}'},
            timeout=10,
        )
        response.raise_for_status()
        return [{'name': b['name'], 'code': b['code']} for b in response.json().get('data', [])]
    except requests.exceptions.RequestException as e:
        logger.error(f"Could not fetch mobile money providers from Paystack: {e}")
        return []


def list_ghana_banks():
    """Ghana bank accounts (GhIPSS rails), fetched live for the same reason."""
    secret_key = getattr(settings, 'PAYSTACK_SECRET_KEY', 'sk_test_mock_afrisolve_secret_key_9999')
    if secret_key.startswith('sk_test_mock'):
        return [{'name': 'Mock Test Bank', 'code': '000000'}]

    try:
        response = requests.get(
            'https://api.paystack.co/bank',
            params={'country': 'ghana', 'currency': 'GHS'},
            headers={'Authorization': f'Bearer {secret_key}'},
            timeout=10,
        )
        response.raise_for_status()
        return [
            {'name': b['name'], 'code': b['code']}
            for b in response.json().get('data', [])
            if b.get('type') == 'ghipss'
        ]
    except requests.exceptions.RequestException as e:
        logger.error(f"Could not fetch banks from Paystack: {e}")
        return []


def resolve_account_number(account_number, bank_code):
    """Looks up the real account holder name for an account number + bank/
    provider code, so the developer can confirm it's really theirs before
    it's saved. Returns None (not an error) if resolution isn't supported
    for this provider — some mobile money networks don't support it, and
    that alone shouldn't block payout setup entirely."""
    secret_key = getattr(settings, 'PAYSTACK_SECRET_KEY', 'sk_test_mock_afrisolve_secret_key_9999')
    if secret_key.startswith('sk_test_mock'):
        return "Mock Test Account"

    try:
        response = requests.get(
            'https://api.paystack.co/bank/resolve',
            params={'account_number': account_number, 'bank_code': bank_code},
            headers={'Authorization': f'Bearer {secret_key}'},
            timeout=10,
        )
        if response.status_code == 200 and response.json().get('status'):
            return response.json()['data'].get('account_name')
        return None
    except requests.exceptions.RequestException as e:
        logger.warning(f"Account resolution failed (non-fatal): {e}")
        return None


def create_transfer_recipient(name, account_number, bank_code, recipient_type):
    """Registers a developer's payout destination with Paystack and returns
    the recipient_code that transfer_funds() uses for every future payout to
    them. Raises PayoutSetupError (message safe to show) on failure."""
    secret_key = getattr(settings, 'PAYSTACK_SECRET_KEY', 'sk_test_mock_afrisolve_secret_key_9999')
    if secret_key.startswith('sk_test_mock'):
        return f"RCP_mock_{account_number}"

    try:
        response = requests.post(
            'https://api.paystack.co/transferrecipient',
            json={
                'type': recipient_type,
                'name': name,
                'account_number': account_number,
                'bank_code': bank_code,
                'currency': 'GHS',
            },
            headers={'Authorization': f'Bearer {secret_key}', 'Content-Type': 'application/json'},
            timeout=15,
        )
        result = response.json()
        if response.status_code == 201 and result.get('status'):
            return result['data']['recipient_code']
        raise PayoutSetupError(result.get('message', 'Paystack could not register this payout account.'))
    except requests.exceptions.RequestException as e:
        raise PayoutSetupError(f"Connection to Paystack failed: {e}") from e
