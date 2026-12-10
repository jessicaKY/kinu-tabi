"""Operator-only Sandbox resource release; provider state remains authoritative.

No public endpoint: invoke through the authenticated operations CLI. All API and
payment-reconcile processes must run this version before enabling the command.
"""
from datetime import timedelta
import json

from sqlalchemy import text

from app.booking import fail, lock, owned
from app.financial_records import matches, capture_state, capture_amount

ACTION = 'SANDBOX_TEST_HOLD_RELEASED'


def released(conn, order):
    return order['payment_environment'] == 'sandbox' and bool(conn.execute(text(
        'SELECT 1 FROM operation_audits WHERE action=:action AND target_id=:id LIMIT 1'
    ), {'action': ACTION, 'id': order['order_no']}).first())


def audit(conn, order, actor, action, details, now):
    conn.execute(text('''INSERT INTO operation_audits
      (actor_uid,action,target_id,details,created_at)
      VALUES (:actor,:action,:id,CAST(:details AS jsonb),:now)'''),
      {'actor': actor, 'action': action, 'id': order['order_no'],
       'details': json.dumps(details), 'now': now})


def release_test_hold(app, order_no, expected_hold_id, actor, reason):
    """Release one expired, unpaid Sandbox hold atomically and idempotently.

    Query only the provider, outside the DB transaction. Re-check all state after
    acquiring the same owner/day locks used by reconciliation. The audit marker
    and resource release commit together; payment_status is never fabricated.
    """
    if not actor or not reason or len(reason) > 300:
        fail('操作人員及原因為必填。', 422)
    with app.state.engine.connect() as conn:
        row = conn.execute(text('SELECT * FROM payment_orders WHERE order_no=:id'),
                           {'id': order_no}).mappings().one_or_none()
        if not row:
            fail('查無訂單。', 404)
        order = dict(row)
        if order['payment_environment'] != 'sandbox' or order['hold_id'] != expected_hold_id:
            fail('僅能解除指定 Sandbox 測試保留。')
    rows = app.state.payment_gateway.records(order)
    if len(rows) != 1 or not matches(order, rows[0]):
        fail('測試金流身分無法唯一確認。')
    history = app.state.payment_gateway.for_order(order).post(
        '/transaction/trade-history', {'rec_trade_id': rows[0]['rec_trade_id']})
    if (type(history.get('status')) is not int or history['status'] != 0 or history.get('rec_trade_id') != rows[0]['rec_trade_id'] or
            history.get('currency') not in ('TWD', '901') or
            not isinstance(history.get('trade_history'), list) or not history['trade_history'] or
            any(not isinstance(h, dict) or type(h.get('action')) is not int or
                h['action'] not in (0, 1, 3, 4, 5, 6) or type(h.get('success')) is not bool
                for h in history['trade_history'])):
        fail('無法確認測試交易歷程。')
    rows = [{**rows[0], 'trade_history': history['trade_history']}]
    with app.state.engine.begin() as conn:
        conn.execute(text("SET LOCAL lock_timeout='5s'"))
        lock(conn, 'owner:' + order['owner_uid'])
        current = owned(conn, 'payment_orders', order_no, order['owner_uid'], True)
        hold = owned(conn, 'resource_holds', expected_hold_id, order['owner_uid'])
        lock(conn, 'day:' + hold['store_id'] + ':' + hold['date'].isoformat())
        hold = owned(conn, 'resource_holds', expected_hold_id, order['owner_uid'], True)
        now = app.state.clock()
        if current['hold_id'] != expected_hold_id or current['payment_environment'] != 'sandbox':
            fail('查核期間交易已變更。')
        if conn.execute(text('SELECT 1 FROM bookings WHERE order_no=:id'), {'id': order_no}).first():
            fail('已有正式預約，不能解除測試保留。')
        if conn.execute(text('SELECT 1 FROM refunds WHERE order_no=:id'), {'id': order_no}).first():
            fail('已有退款紀錄，需另行查核。')
        if released(conn, current):
            if hold['status'] != 'RELEASED':
                fail('測試解除紀錄與資源狀態不一致。')
            return {'released': True, 'alreadyReleased': True}
        if (len(rows) != 1 or not matches(current, rows[0]) or
                type(rows[0].get('record_status')) is not int or
                rows[0]['record_status'] not in (-1, 4, 5) or
                capture_state(rows[0]) in ('AUTHORIZED', 'CAPTURED') or
                any(h.get('action') in (0, 1, 3, 6) and
                    (h.get('success') is True or h.get('is_pending') is True)
                    for h in history['trade_history'])):
            fail('測試金流身分或授權狀態不允許解除。')
        if (current['payment_status'] != 'PAYMENT_PENDING' or hold['status'] != 'PAYMENT_PENDING' or
                current.get('capture_status') in ('AUTHORIZED', 'CAPTURED') or
                current.get('captured_amount') not in (None, 0) or
                current['created_at'] + timedelta(minutes=20) > now or hold['expires_at'] > now):
            fail('僅可解除已逾期且沒有授權的待確認測試單。')
        audit(conn, current, actor, ACTION,
              {'reason': reason, 'holdId': expected_hold_id,
               'providerStatusAtRelease': rows[0]['record_status'],
               'providerTransactionClosed': False}, now)
        conn.execute(text("UPDATE resource_holds SET status='RELEASED' WHERE id=:id"),
                     {'id': expected_hold_id})
        return {'released': True, 'alreadyReleased': False}


def reconcile_released(conn, order, records, now):
    """Quarantine late provider results: never book, refund, or reacquire stock."""
    if not released(conn, order):
        return False
    if len(records) != 1 or not matches(order, records[0]):
        return True
    record = records[0]
    status = record.get('record_status')
    if type(status) is not int:
        return True
    capture = capture_state(record)
    amount = capture_amount(order, record)
    if status != order['provider_status'] or capture != order['capture_status']:
        # UNKNOWN on the original pending record is not a late payment event.
        if status != 4 or capture in ('AUTHORIZED', 'CAPTURED'):
            audit(conn, order, 'system:sandbox-reconcile', 'SANDBOX_RELEASED_PROVIDER_CHANGED',
                  {'providerStatus': status, 'captureStatus': capture,
                   'requiresReview': capture in ('AUTHORIZED', 'CAPTURED')}, now)
    conn.execute(text('''UPDATE payment_orders SET provider_status=:status,
      rec_trade_id=COALESCE(rec_trade_id,:rec),updated_at=:now,
      capture_status=CASE WHEN capture_status='CAPTURED' OR :capture='UNKNOWN'
        THEN capture_status ELSE :capture END,
      captured_amount=COALESCE(:amount,captured_amount),
      review_reason=:reason WHERE order_no=:id'''),
      {'id': order['order_no'], 'status': status, 'rec': record['rec_trade_id'],
       'now': now, 'capture': capture, 'amount': amount,
       'reason': 'SANDBOX_RELEASED_LATE_PAYMENT' if (capture in ('AUTHORIZED', 'CAPTURED') or
                  order['capture_status'] in ('AUTHORIZED', 'CAPTURED'))
                 else 'SANDBOX_TEST_RELEASED'})
    return True
