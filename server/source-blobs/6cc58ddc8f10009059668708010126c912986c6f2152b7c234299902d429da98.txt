"""TapPay adapter with pinned order environments; never stores prime/card data."""
from datetime import datetime, timedelta, timezone
import os
import hashlib
import hmac
from urllib.parse import urlencode, urlsplit

import httpx

BASE = 'https://sandbox.tappaysdk.com/tpc'
BASES = {'sandbox': BASE, 'production': 'https://prod.tappaysdk.com/tpc'}


CANONICAL = 'https://www.jessicakylin.com'


def payment_url(value):
    """Only the HTTPS TapPay redirect origin; never a browser supplied URL."""
    if not isinstance(value, str) or len(value) > 4096:
        return None
    try:
        parsed = urlsplit(value)
        host = parsed.hostname or ''
        if (parsed.scheme == 'https' and (host == 'tappaysdk.com' or host.endswith('.tappaysdk.com'))
                and not parsed.username and not parsed.password and parsed.port in (None, 443)
                and not any(c.isspace() or ord(c) < 32 for c in value) and '\\' not in value):
            return value
    except ValueError:
        pass
    return None


def notify_token(gateway, order):
    gateway = gateway.for_order(order)
    return hmac.new(gateway.partner_key.encode(), ('3ds-notify:' + order['order_no']).encode(), hashlib.sha256).hexdigest()


class ProviderUnavailable(Exception):
    pass


class TapPay:
    def __init__(self, environment=None):
        self.environment = environment or os.environ.get('TAPPAY_ENVIRONMENT', 'sandbox')
        production = self.environment == 'production'
        prefix = 'TAPPAY_PRODUCTION_' if production else 'TAPPAY_'
        self.partner_key = os.environ.get(prefix+'PARTNER_KEY', '')
        self.merchant_id = os.environ.get(prefix+'MERCHANT_ID', '')
        # Production never falls back to the existing Sandbox credentials.
        self.enabled = (self.environment in BASES and os.environ.get('TAPPAY_ENABLED') == 'true'
                        and bool(self.partner_key and self.merchant_id)
                        and (not production or os.environ.get('TAPPAY_PRODUCTION_READY') == 'true'))

    def for_order(self, order):
        environment = order.get('payment_environment', 'sandbox')
        gateway = self if environment == self.environment else TapPay(environment)
        if (not gateway.enabled or order['merchant_id'] != gateway.merchant_id or
                order['currency'] != 'TWD'):
            raise ProviderUnavailable()
        return gateway

    def post(self, path, body):
        if not self.enabled:
            raise ProviderUnavailable()
        try:
            # Never log body, prime, provider response or exception strings.
            result = httpx.post(BASES[self.environment] + path, headers={'x-api-key': self.partner_key},
                                json={**body, 'partner_key': self.partner_key}, timeout=35)
            result.raise_for_status()
            payload = result.json()
            if not isinstance(payload, dict):
                raise ValueError()
            return payload
        except (httpx.HTTPError, ValueError, TypeError):
            raise ProviderUnavailable() from None

    def pay(self, order, prime, contact):
        gateway = self.for_order(order)
        # The total and identifiers originate in the persisted server order, never a browser amount.
        result_path = '/booking?' + urlencode({'order': order['order_no'], **({'hold': order['hold_id']} if order.get('hold_id') else {})})
        return gateway.post('/payment/pay-by-prime', {
            'prime': prime, 'merchant_id': gateway.merchant_id, 'amount': order['total'],
            'currency': 'TWD', 'order_number': order['order_no'],
            'bank_transaction_id': order['bank_transaction_id'], 'details': 'KINU TABI 和服體驗',
            'cardholder': {'name': contact['name'], 'email': contact['email'], 'phone_number': contact['phone']},
            'remember': False, 'three_domain_secure': True, 'delay_capture_in_days': 0,
            'result_url': {
                'frontend_redirect_url': CANONICAL + result_path,
                'backend_notify_url': CANONICAL + '/api/payments/tappay/notify?' + urlencode({
                    'order': order['order_no'], 'token': notify_token(gateway, order)}),
                'go_back_url': CANONICAL + result_path,
            },
        })

    def records(self, order):
        gateway = self.for_order(order)
        # Filter by original bank ID even if Pay-by-Prime timed out before returning rec_trade_id.
        end = min(datetime.now(timezone.utc), order['created_at'] + timedelta(days=89))
        filters = {'time': {'start_time': int((order['created_at']-timedelta(minutes=5)).timestamp()*1000),
                            'end_time': int(end.timestamp()*1000)},
                   'bank_transaction_id': order['bank_transaction_id'],
                   'merchant_id': [order['merchant_id']]}
        if order['rec_trade_id']:
            filters['rec_trade_id'] = order['rec_trade_id']
        result = gateway.post('/transaction/query', {'records_per_page': 200, 'page': 0, 'filters': filters})
        if result.get('status') not in (0, 2):
            raise ProviderUnavailable()
        rows = result.get('trade_records', [])
        if not isinstance(rows, list) or result.get('total_page_count', 1) > 1:
            raise ProviderUnavailable()
        from app.financial_records import matches
        if len(rows)==1 and matches(order,rows[0]) and rows[0].get('record_status') in (2,3,5):
            history=gateway.post('/transaction/trade-history',{'rec_trade_id':rows[0]['rec_trade_id']})
            if (history.get('status')!=0 or history.get('rec_trade_id')!=rows[0]['rec_trade_id'] or
                    history.get('currency') not in ('TWD','901') or not isinstance(history.get('trade_history'),list)):
                raise ProviderUnavailable()
            # The observed Sandbox Trade History response uses numeric ISO TWD code "901".
            # Base Record, order and every public amount remain strictly TWD.
            rows[0]={**rows[0],'trade_history':history['trade_history']}
        return rows

    def refund(self, order, refund):
        gateway = self.for_order(order)
        if not order['rec_trade_id']:
            raise ProviderUnavailable()
        return gateway.post('/transaction/refund',{'rec_trade_id':order['rec_trade_id'],
                          'amount':refund['amount'],'bank_refund_id':refund['bank_refund_id']})
