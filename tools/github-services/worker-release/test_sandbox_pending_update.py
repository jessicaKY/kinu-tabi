import copy
from contextlib import redirect_stdout
from datetime import datetime, timezone
import importlib.util
import io
import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
for folder in (HERE, HERE.parent/'offline-release', HERE.parent/'api-release', HERE.parent/'aws-preparation'):
    sys.path.insert(0, str(folder))
from update_host import SANDBOX_PENDING_CHECK, UpdateHost
import update_plan
from test_worker_update import plan, NOW
from common import digest

namespace = {}
exec(compile(SANDBOX_PENDING_CHECK, 'pending-readonly-script', 'exec'), namespace)
financial_path = HERE.parents[2]/'backend/app/financial_records.py'
spec = importlib.util.spec_from_file_location('app.financial_records', financial_path)
financial = importlib.util.module_from_spec(spec)
spec.loader.exec_module(financial)


class PendingSafety(unittest.TestCase):
    def setUp(self):
        self.order = dict(order_no='unit-order', hold_id='unit-hold', payment_environment='sandbox',
            payment_status='PAYMENT_PENDING', capture_status='UNKNOWN', captured_amount=None,
            created_at=datetime.fromtimestamp(NOW-3600, timezone.utc), bank_transaction_id='unit-bank',
            merchant_id='unit-merchant', rec_trade_id='unit-record', total=100)
        self.hold = dict(id='unit-hold', status='PAYMENT_PENDING',
            expires_at=datetime.fromtimestamp(NOW-1200, timezone.utc))
        self.record = dict(order_number='unit-order', bank_transaction_id='unit-bank',
            merchant_id='unit-merchant', rec_trade_id='unit-record', original_amount=100,
            currency='TWD', record_status=4, is_captured=False)
        self.history = dict(status=0, currency='901', rec_trade_id='unit-record',
            trade_history=[dict(action=4, success=True, is_pending=False)])
        self.allowance = dict(version=1, orderHoldSha256=namespace['fingerprint'](self.order))
        self.modules = patch.dict(sys.modules, {'app': types.ModuleType('app'), 'app.financial_records': financial})
        self.modules.start()
        self.addCleanup(self.modules.stop)

    def verify(self, bookings=0, refunds=0, records=None):
        return namespace['verify_pending'](self.order,self.hold,bookings,refunds,
            [self.record] if records is None else records,self.history,self.allowance,NOW)

    def test_exact_expired_pending_only(self):
        self.assertEqual(self.verify(), self.allowance['orderHoldSha256'])

    def test_production_other_order_hold_and_state_rejected(self):
        for field, value in [('payment_environment','production'),('payment_status','REVIEW_REQUIRED'),
                ('order_no','other-order'),('hold_id','other-hold'),('capture_status','AUTHORIZED'),
                ('captured_amount',0),('captured_amount',100)]:
            before=copy.deepcopy(self.order)
            with self.subTest(field=field,value=value):
                self.order[field]=value
                with self.assertRaises(AssertionError): self.verify()
            self.order=before

    def test_age_expiry_and_booking_refund_conflicts(self):
        self.order['created_at']=datetime.fromtimestamp(NOW-1199,timezone.utc)
        with self.assertRaises(AssertionError): self.verify()
        self.order['created_at']=datetime.fromtimestamp(NOW-3600,timezone.utc)
        self.hold['expires_at']=datetime.fromtimestamp(NOW+1,timezone.utc)
        with self.assertRaises(AssertionError): self.verify()
        self.hold['expires_at']=datetime.fromtimestamp(NOW-1,timezone.utc)
        for bookings,refunds in [(1,0),(0,1),(True,0)]:
            with self.assertRaises(AssertionError): self.verify(bookings,refunds)

    def test_provider_authorization_capture_duplicate_identity(self):
        for field,value in [('record_status',0),('record_status',1),('record_status',5),
                ('record_status',False),('is_captured',True),('currency','JPY'),
                ('bank_transaction_id','other'),('original_amount',101),
                ('trade_history',[dict(action=0,success=True)])]:
            before=copy.deepcopy(self.record)
            with self.subTest(field=field,value=value):
                self.record[field]=value
                with self.assertRaises(AssertionError): self.verify()
            self.record=before
        for records in [[],[self.record,self.record]]:
            with self.assertRaises(AssertionError): self.verify(records=records)

    def test_history_auth_capture_refund_unknown_or_wrong_identity(self):
        for field,value in [('status',1),('status',False),('currency','JPY'),('rec_trade_id','other'),
                ('trade_history',[]),('trade_history',[dict(action=0,success=True,is_pending=False)]),
                ('trade_history',[dict(action=1,success=True,is_pending=True)]),
                ('trade_history',[dict(action=2,success=True,is_pending=False)]),
                ('trade_history',[dict(action=4,success=False,is_pending=False)]),
                ('trade_history',[dict(action=4,success=True,is_pending=None)])]:
            before=copy.deepcopy(self.history)
            with self.subTest(field=field,value=value):
                self.history[field]=value
                with self.assertRaises(AssertionError): self.verify()
            self.history=before

    def test_allowance_is_optional_exact_and_payment_worker_only(self):
        p=plan(['payment-reconcile']); update_plan.validate(p,NOW)
        p['sandboxPendingAllowance']=self.allowance;update_plan.validate(p,NOW)
        for value in [dict(self.allowance,version=True),dict(self.allowance,version=2),
                dict(self.allowance,orderHoldSha256='bad'),dict(self.allowance,extra=True)]:
            p['sandboxPendingAllowance']=value
            with self.assertRaises(ValueError):update_plan.validate(p,NOW)
        p=plan(['hold-expiry']);p['sandboxPendingAllowance']=self.allowance
        with self.assertRaises(ValueError):update_plan.validate(p,NOW)

    def test_real_readonly_script_rejects_database_race_and_disposes_engine(self):
        outer=self
        class Row:
            def __init__(self,value):self.value=value
            def mappings(self):return self
            def one(self):return self.value
            def scalar_one(self):return self.value
            def __iter__(self):return iter(self.value)
        class Connection:
            def __init__(self,engine):self.engine=engine;self.index=engine.snapshots;engine.snapshots+=1
            def __enter__(self):return self
            def __exit__(self,*_):pass
            def rollback(self):self.engine.rollbacks+=1
            def execute(self,query,params=None):
                self.engine.queries.append(query)
                if query.startswith('SET '):return None
                if 'FROM payment_orders' in query:
                    row=copy.deepcopy(outer.order)
                    if self.engine.race and self.index:row['capture_status']='AUTHORIZED'
                    return Row([row])
                if 'FROM resource_holds' in query:return Row(copy.deepcopy(outer.hold))
                return Row(0)
        class Engine:
            def __init__(self,race):self.race=race;self.snapshots=0;self.disposed=False;self.rollbacks=0;self.queries=[]
            def connect(self):return Connection(self)
            def dispose(self):self.disposed=True
        class Provider:
            def __init__(self,environment):outer.assertEqual(environment,'sandbox');self.environment=environment
            def records(self,order):return [copy.deepcopy(outer.record)]
            def for_order(self,order):return self
            def post(self,path,body):
                outer.assertEqual(path,'/transaction/trade-history')
                return copy.deepcopy(outer.history)
        for race in [False,True]:
            engine=Engine(race)
            database=types.ModuleType('app.database');database.get_engine=lambda:engine
            tappay=types.ModuleType('app.tappay');tappay.TapPay=Provider
            sqlalchemy=types.ModuleType('sqlalchemy');sqlalchemy.text=lambda x:x
            namespace_copy={};exec(SANDBOX_PENDING_CHECK,namespace_copy)
            output=io.StringIO()
            with patch.dict(sys.modules,{'app.database':database,'app.tappay':tappay,'sqlalchemy':sqlalchemy}), \
                    patch.object(namespace_copy['time'],'time',return_value=NOW),redirect_stdout(output):
                if race:
                    with self.assertRaises(AssertionError):namespace_copy['run'](self.allowance)
                else:
                    namespace_copy['run'](self.allowance)
                    self.assertTrue(json.loads(output.getvalue())['snapshotUnchanged'])
            self.assertTrue(engine.disposed)
            self.assertEqual(engine.rollbacks,2)
            self.assertEqual(sum(q=='SET TRANSACTION READ ONLY' for q in engine.queries),2)
            self.assertTrue(all(q.startswith(('SET ','SELECT ')) for q in engine.queries))
            if race:self.assertFalse(output.getvalue())

    def host(self, counts):
        host=object.__new__(UpdateHost);host.plan=plan(['payment-reconcile'])
        host.plan['sandboxPendingAllowance']=self.allowance;host.clock=lambda:NOW
        self.counts=patch('update_host.BootstrapHost.readonly_counts',return_value=counts)
        self.counts.start();self.addCleanup(self.counts.stop)
        return host

    def test_other_external_work_or_missing_allowance_fails_before_command(self):
        for counts in [dict(schema='0019_image_edits',payments=2,refunds=0,mail=0,try_on=0),
                dict(schema='0019_image_edits',payments=1,refunds=1,mail=0,try_on=0)]:
            host=self.host(counts);host.command=lambda *_:self.fail('provider script must not run')
            with self.assertRaises(ValueError):host.external_idle()
        host=self.host(dict(schema='0019_image_edits',payments=1,refunds=0,mail=0,try_on=0))
        host.plan.pop('sandboxPendingAllowance');host.command=lambda *_:self.fail('default must remain blocked')
        with self.assertRaises(ValueError):host.external_idle()

    def test_proof_freshness_identity_and_truthful_pending_required(self):
        host=self.host(dict(schema='0019_image_edits',payments=1,refunds=0,mail=0,try_on=0))
        proof=dict(version=1,orderHoldSha256=self.allowance['orderHoldSha256'],pendingCount=1,
            providerPendingOnly=True,snapshotUnchanged=True,checkedAt=NOW)
        host.command=lambda args,*_:json.dumps(proof).encode()
        host.external_idle()
        for field,value in [('checkedAt',NOW-16),('orderHoldSha256','a'*64),('pendingCount',True),
                ('snapshotUnchanged',False),('providerPendingOnly',False)]:
            changed=dict(proof);changed[field]=value;host.command=lambda *_,p=changed:json.dumps(p).encode()
            with self.assertRaises(ValueError):host.external_idle()


if __name__ == '__main__': unittest.main()
