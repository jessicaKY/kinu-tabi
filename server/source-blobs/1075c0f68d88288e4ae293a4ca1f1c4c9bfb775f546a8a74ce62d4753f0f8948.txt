"""Allowlisted bank record verification shared by payment and refund reconciliation."""


def matches(order,record):
    original=record.get('original_amount',record.get('amount'))
    return (record.get('order_number')==order['order_no'] and
        record.get('bank_transaction_id')==order['bank_transaction_id'] and
        record.get('merchant_id')==order['merchant_id'] and record.get('currency')=='TWD' and
        type(original) is int and original==order['total'] and
        isinstance(record.get('rec_trade_id'),str) and
        (not order['rec_trade_id'] or record['rec_trade_id']==order['rec_trade_id']))


def capture_state(record):
    status=record.get('record_status')
    history=record.get('trade_history',[])
    if status==5:return 'VOIDED'
    if status==1:return 'CAPTURED'
    if isinstance(history,list) and any(isinstance(h,dict) and h.get('action')==1 and h.get('success') is True for h in history):return 'CAPTURED'
    if status==0:return 'AUTHORIZED'
    return 'UNKNOWN'


def capture_amount(order,record):
    history=record.get('trade_history',[])
    values={h['amount'] for h in history if isinstance(h,dict) and h.get('action')==1 and h.get('success') is True
            and h.get('is_pending') is not True and type(h.get('amount')) is int and 0<=h['amount']<=order['total']} if isinstance(history,list) else set()
    if len(values)==1:return values.pop()
    if len(values)>1:return None
    if record.get('record_status')==1 and type(record.get('amount')) is int and 0<=record['amount']<=order['total']:return record['amount']
    if record.get('record_status') in (0,5) and order.get('capture_status')!='CAPTURED':return 0
    return None
