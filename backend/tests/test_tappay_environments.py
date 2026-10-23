"""Environment routing contracts only; zero provider requests or actual money."""
from datetime import datetime, timezone
import os
import unittest
from unittest.mock import patch
import httpx
from app.tappay import TapPay, ProviderUnavailable, BASES

ENV = {'TAPPAY_ENABLED':'true','TAPPAY_ENVIRONMENT':'sandbox','TAPPAY_PARTNER_KEY':'sandbox-fixture-key',
       'TAPPAY_MERCHANT_ID':'sandbox-fixture-merchant','TAPPAY_PRODUCTION_PARTNER_KEY':'production-fixture-key',
       'TAPPAY_PRODUCTION_MERCHANT_ID':'production-fixture-merchant','TAPPAY_PRODUCTION_READY':'true'}


class EnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, ENV); self.env.start(); self.addCleanup(self.env.stop)
        self.calls=[]
        def post(url, **kwargs):
            self.calls.append((url,kwargs))
            return httpx.Response(200,json={'status':0,'trade_records':[]},request=httpx.Request('POST',url))
        self.http=patch('app.tappay.httpx.post',side_effect=post);self.http.start();self.addCleanup(self.http.stop)
    def order(self, environment='sandbox'):
        return {'payment_environment':environment,'merchant_id':environment+'-fixture-merchant','currency':'TWD','total':12000,
                'order_no':'fixture','bank_transaction_id':'fixture','rec_trade_id':'fixture','created_at':datetime.now(timezone.utc)}
    def assert_request(self, environment, path):
        url,kwargs=self.calls[-1]
        self.assertEqual(url,BASES[environment]+path)
        self.assertEqual(kwargs['headers']['x-api-key'],environment+'-fixture-key')
        self.assertEqual(kwargs['json']['partner_key'],environment+'-fixture-key')
    def test_production_requires_explicit_ready(self):
        os.environ['TAPPAY_PRODUCTION_READY']='false'
        self.assertFalse(TapPay('production').enabled)
        with self.assertRaises(ProviderUnavailable):TapPay('production').pay(self.order('production'),'fixture',{'name':'Fixture','email':'fixture@example.invalid','phone':'0900000000'})
        self.assertFalse(self.calls)
    def test_production_never_uses_sandbox_keys(self):
        os.environ['TAPPAY_PRODUCTION_PARTNER_KEY']=''
        self.assertFalse(TapPay('production').enabled)
        with self.assertRaises(ProviderUnavailable):TapPay('production').records(self.order('production'))
        self.assertFalse(self.calls)
    def test_unknown_environment_disabled(self):
        self.assertFalse(TapPay('invalid').enabled)
        with self.assertRaises(ProviderUnavailable):TapPay('invalid').post('/payment/pay-by-prime',{})
    def test_global_disable_blocks_both_environments(self):
        os.environ['TAPPAY_ENABLED']='false'
        self.assertFalse(TapPay('sandbox').enabled);self.assertFalse(TapPay('production').enabled)
    def test_each_environment_payment(self):
        for environment in BASES:
            TapPay(environment).pay(self.order(environment),'fixture',{'name':'Fixture','email':'fixture@example.invalid','phone':'0900000000'})
            self.assert_request(environment,'/payment/pay-by-prime')
            self.assertEqual(self.calls[-1][1]['json']['amount'],12000)
    def test_production_default_queries_old_sandbox_order_in_sandbox(self):
        os.environ['TAPPAY_ENVIRONMENT']='production'
        TapPay().records(self.order())
        self.assert_request('sandbox','/transaction/query')
    def test_sandbox_default_queries_production_order_in_production(self):
        TapPay().records(self.order('production'))
        self.assert_request('production','/transaction/query')
    def test_legacy_orders_default_to_sandbox(self):
        order=self.order();del order['payment_environment']
        TapPay('production').records(order)
        self.assert_request('sandbox','/transaction/query')
    def test_refunds_use_order_environment(self):
        for environment in BASES:
            TapPay('sandbox' if environment=='production' else 'production').refund(self.order(environment),{'amount':3000,'bank_refund_id':'fixture'})
            self.assert_request(environment,'/transaction/refund')
    def test_wrong_merchant_rejected_without_query(self):
        order=self.order();order['merchant_id']='other'
        with self.assertRaises(ProviderUnavailable):TapPay().records(order)
        self.assertFalse(self.calls)
    def test_wrong_currency_rejected_without_query(self):
        order=self.order();order['currency']='USD'
        with self.assertRaises(ProviderUnavailable):TapPay().records(order)
        self.assertFalse(self.calls)
    def test_unknown_order_environment_rejected_without_query(self):
        order=self.order();order['payment_environment']='invalid'
        with self.assertRaises(ProviderUnavailable):TapPay().records(order)
        self.assertFalse(self.calls)
    def test_missing_original_credentials_never_queries_another_environment(self):
        os.environ['TAPPAY_PARTNER_KEY']=''
        with self.assertRaises(ProviderUnavailable):TapPay('production').records(self.order())
        self.assertFalse(self.calls)


if __name__=='__main__':unittest.main()
