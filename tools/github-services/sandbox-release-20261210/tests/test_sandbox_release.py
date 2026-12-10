"""Isolated PostgreSQL integration checks; fake provider only, no payment API.

Run with POSTGRES_DB ending in _sandbox_release_check. Creates only this empty
test DB's schema; refuses normal application databases.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Event
from types import SimpleNamespace
import unittest

from fastapi import HTTPException
from sqlalchemy import text

from app.database import get_engine
from app.orders import reconcile, order_result
from app.sandbox_release import release_test_hold, ACTION

NOW = datetime(2030, 1, 1, tzinfo=timezone.utc)


class Gateway:
    def __init__(self):
        self.status = 4
        self.mode = 'normal'
        self.entered = self.resume = None

    def for_order(self, order):
        assert order['payment_environment'] == 'sandbox'
        return self

    def post(self, path, body):
        assert path == '/transaction/trade-history'
        rows = [{'action': 4, 'success': True, 'is_pending': False}]
        if self.mode == 'capture-history':
            rows.append({'action': 1, 'success': True, 'amount': 100})
        if self.mode == 'auth-history':
            rows.append({'action': 0, 'success': True})
        if self.mode == 'refund-history':
            rows.append({'action': 3, 'success': False, 'is_pending': True})
        return {'status': 0, 'rec_trade_id': body['rec_trade_id'],
                'currency': 'TWD' if self.mode != 'bad-history' else 'USD', 'trade_history': rows}

    def records(self, order):
        if self.entered:
            self.entered.set()
            assert self.resume.wait(10)
        r = {'order_number': order['order_no'], 'merchant_id': order['merchant_id'],
             'bank_transaction_id': order['bank_transaction_id'], 'currency': 'TWD',
             'amount': order['total'], 'rec_trade_id': 'fixture-provider',
             'record_status': self.status}
        if self.mode == 'mismatch':
            r['amount'] += 1
        if self.mode == 'capture-history':
            r['trade_history'] = [{'action': 1, 'success': True, 'amount': order['total']}]
        if self.mode == 'empty':
            return []
        return [r, r] if self.mode == 'duplicates' else [r]


class Checks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = get_engine()
        with cls.engine.begin() as c:
            assert c.execute(text('SELECT current_database()')).scalar_one().endswith('_sandbox_release_check')
            assert not c.execute(text("SELECT 1 FROM information_schema.tables WHERE table_schema='public'")).first()
            for sql in [
                'CREATE TABLE account_deletions(uid text)',
                '''CREATE TABLE resource_holds(id text PRIMARY KEY,owner_uid text,store_id text,date date,
                   status text,expires_at timestamptz)''',
                '''CREATE TABLE payment_orders(order_no text PRIMARY KEY,owner_uid text,hold_id text,
                   payment_environment text,payment_status text,total int,currency text,merchant_id text,
                   bank_transaction_id text,rec_trade_id text,capture_status text,captured_amount int,
                   provider_status int,created_at timestamptz,updated_at timestamptz,next_check_at timestamptz,
                   last_checked_at timestamptz,reconcile_attempts int DEFAULT 0,review_reason text)''',
                'CREATE TABLE bookings(booking_no text,order_no text,status text)',
                '''CREATE TABLE refunds(id text,order_no text,status text,amount int,currency text,
                   is_captured boolean,created_at timestamptz)''',
                '''CREATE TABLE operation_audits(id bigint GENERATED ALWAYS AS IDENTITY,actor_uid text,
                   action text,target_id text,details jsonb,created_at timestamptz)''',
            ]:
                c.execute(text(sql))

    def setUp(self):
        self.g = Gateway()
        self.app = SimpleNamespace(state=SimpleNamespace(engine=self.engine, payment_gateway=self.g, clock=lambda: NOW))
        with self.engine.begin() as c:
            c.execute(text('TRUNCATE refunds,bookings,operation_audits,payment_orders,resource_holds'))
            c.execute(text("INSERT INTO resource_holds VALUES ('hold','owner','store','2030-01-01','PAYMENT_PENDING',:expiry)"), {'expiry': NOW-timedelta(minutes=25)})
            c.execute(text('''INSERT INTO payment_orders(order_no,owner_uid,hold_id,payment_environment,
              payment_status,total,currency,merchant_id,bank_transaction_id,rec_trade_id,capture_status,
              provider_status,created_at,next_check_at) VALUES ('order','owner','hold','sandbox','PAYMENT_PENDING',
              100,'TWD','fixture-merchant','fixture-bank','fixture-provider','UNKNOWN',4,:created,:due)'''),
              {'created': NOW-timedelta(hours=1), 'due': NOW})

    def sql(self, statement, values=None):
        with self.engine.begin() as c:
            r = c.execute(text(statement), values or {})
            return r.scalar() if r.returns_rows else None

    def release(self):
        return release_test_hold(self.app, 'order', 'hold', 'fixture-operator', 'Synthetic test ended')

    def assert_released(self):
        self.assertEqual(self.sql("SELECT status FROM resource_holds"), 'RELEASED')
        self.assertEqual(self.sql("SELECT payment_status FROM payment_orders"), 'PAYMENT_PENDING')
        self.assertEqual(self.sql('SELECT count(*) FROM bookings'), 0)
        self.assertEqual(self.sql('SELECT count(*) FROM refunds'), 0)

    def due(self):
        self.sql('UPDATE payment_orders SET next_check_at=:now', {'now': NOW})

    def test_atomic_release_truth_and_idempotence(self):
        self.assertFalse(self.release()['alreadyReleased'])
        self.assertTrue(self.release()['alreadyReleased'])
        self.assert_released()
        self.assertEqual(self.sql('SELECT count(*) FROM operation_audits WHERE action=:action', {'action': ACTION}), 1)
        with self.engine.connect() as c:
            row=c.execute(text('SELECT * FROM payment_orders')).mappings().one()
            result=order_result(c,row)
        self.assertIsNone(result['paymentUrl'])
        self.assertEqual(result['status'], 'CANCELLED')

    def test_production_and_wrong_hold_rejected(self):
        self.sql("UPDATE payment_orders SET payment_environment='production'")
        with self.assertRaises(HTTPException): self.release()
        self.sql("UPDATE payment_orders SET payment_environment='sandbox'")
        with self.assertRaises(HTTPException): release_test_hold(self.app,'order','other','actor','reason')
        self.assertEqual(self.sql('SELECT count(*) FROM operation_audits'),0)

    def test_young_live_authorized_captured_or_conflicted_rejected(self):
        for change, restore in [
            ("created_at=:now", "created_at=:old"),
            ("payment_status='AUTHORIZED'", "payment_status='PAYMENT_PENDING'"),
            ("capture_status='CAPTURED'", "capture_status='UNKNOWN'"),
            ("captured_amount=1", 'captured_amount=NULL')]:
            self.sql('UPDATE payment_orders SET '+change, {'now':NOW})
            with self.assertRaises(HTTPException): self.release()
            self.sql('UPDATE payment_orders SET '+restore, {'old':NOW-timedelta(hours=1)})
        self.sql('UPDATE resource_holds SET expires_at=:future',{'future':NOW+timedelta(minutes=1)})
        with self.assertRaises(HTTPException): self.release()
        self.sql('UPDATE resource_holds SET expires_at=:past',{'past':NOW-timedelta(hours=1)})
        self.sql("INSERT INTO bookings VALUES ('booking','order','CONFIRMED')")
        with self.assertRaises(HTTPException): self.release()
        self.sql('DELETE FROM bookings')
        self.sql("INSERT INTO refunds(id,order_no,status) VALUES ('refund','order','REQUESTED')")
        with self.assertRaises(HTTPException): self.release()

    def test_provider_ambiguity_and_hidden_capture_rejected(self):
        for mode in ('mismatch','empty','duplicates','capture-history','auth-history','refund-history','bad-history'):
            self.g.mode=mode
            with self.assertRaises(HTTPException): self.release()
        self.g.mode='normal'
        for status in (0,1,2,3):
            self.g.status=status
            with self.assertRaises(HTTPException): self.release()

    def test_late_auth_capture_failure_do_not_book_or_refund(self):
        self.release()
        for status in (4,0,1,5,-1):
            self.g.status=status;self.due();reconcile(self.app,'order')
            self.assert_released()
            self.assertEqual(self.sql('SELECT provider_status FROM payment_orders'),status)

    def test_inflight_reconcile_after_release_uses_marker(self):
        entered,resume=Event(),Event()
        slow=Gateway();slow.status=1;slow.entered=entered;slow.resume=resume
        other=SimpleNamespace(state=SimpleNamespace(engine=self.engine,payment_gateway=slow,clock=lambda:NOW))
        with ThreadPoolExecutor(1) as pool:
            job=pool.submit(reconcile,other,'order')
            self.assertTrue(entered.wait(5))
            try:self.release()
            finally:resume.set()
            job.result(timeout=10)
        self.assert_released()
        self.assertEqual(self.sql('SELECT review_reason FROM payment_orders'),'SANDBOX_RELEASED_LATE_PAYMENT')

    def test_concurrent_release_single_audit(self):
        with ThreadPoolExecutor(2) as pool:
            results=list(pool.map(lambda _:self.release(),range(2)))
        self.assertEqual(sum(not r['alreadyReleased'] for r in results),1)
        self.assert_released()


if __name__ == '__main__':
    unittest.main()
