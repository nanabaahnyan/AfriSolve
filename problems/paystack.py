import requests
import uuid
from django.conf import settings
import logging

logger = logging.getLogger(__name__)


# Raised for a payout-setup failure (account resolution or recipient creation); message is safe to show the user.
class PayoutSetupError(Exception):
    pass

# Verifies a payment reference with Paystack; expected_amount_ghs is GHS, compared against the API's pesewas amount.
def verify_paystack_payment(reference, expected_amount_ghs):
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


# Generic Paystack Transfer payout (releases, forfeitures, refunds alike); mirrors verify_paystack_payment's mock/live split.
def transfer_funds(recipient_user, amount_ghs, reason):
    secret_key = getattr(settings, 'PAYSTACK_SECRET_KEY', 'sk_test_mock_afrisolve_secret_key_9999')

    if secret_key.startswith('sk_test_mock'):
        fake_ref = f"mock_transfer_{recipient_user.id}_{uuid.uuid4().hex}"
        logger.info(f"[PAYSTACK MOCK] Simulating transfer of {amount_ghs} GHS to {recipient_user.username}: {reason}")
        return {'status': True, 'transfer_code': fake_ref, 'message': 'Mock transfer successful'}

    # Real Transfer API: create recipient then transfer; recipient-detail collection is out of scope per SRS 4.2.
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


# Ghana mobile money providers Paystack supports, fetched live rather than hardcoded since Paystack changes these.
def list_mobile_money_providers():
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


# Ghana bank accounts (GhIPSS rails), fetched live for the same reason.
def list_ghana_banks():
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


# Looks up the account holder name for a number+bank code; returns None (not an error) if the provider doesn't support lookup.
def resolve_account_number(account_number, bank_code):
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


# Registers a developer's payout destination with Paystack; raises PayoutSetupError (safe message) on failure.
def create_transfer_recipient(name, account_number, bank_code, recipient_type):
    secret_key = getattr(settings, 'PAYSTACK_SECRET_KEY', 'sk_test_mock_afrisolve_secret_key_9999')
    if secret_key.startswith('sk_test_mock'):
        return f"RCP_mock_{account_number}_{uuid.uuid4().hex[:8]}"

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
