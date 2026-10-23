"""Test real HTTP adapter contract for separate Record and Trade History APIs."""
from datetime import datetime,timezone
from unittest.mock import patch
import httpx
from app.tappay import TapPay,ProviderUnavailable
from app.financial_records import capture_amount


def main():
    order={'order_no':'KTFIXTURE','bank_transaction_id':'BKFIXTURE','merchant_id':'fixture-merchant',
      'rec_trade_id':'RTFIXTURE','currency':'TWD','total':12000,'created_at':datetime.now(timezone.utc),'capture_status':'UNKNOWN'}
    record={'order_number':'KTFIXTURE','bank_transaction_id':'BKFIXTURE','merchant_id':'fixture-merchant',
      'rec_trade_id':'RTFIXTURE','currency':'TWD','amount':0,'original_amount':12000,'record_status':3}
    history={'status':0,'rec_trade_id':'RTFIXTURE','currency':'TWD','trade_history':[
      {'action':1,'amount':12000,'success':True},{'action':3,'amount':12000,'success':True,'is_pending':False,'refund_id':'FFIXTURE'}]}
    checks=[]
    def ok(label,value=True):assert value,label;checks.append(label)
    calls=[];override=[{}]
    def post(url,**kwargs):
        calls.append(url)
        body={'status':0,'total_page_count':1,'trade_records':[record]} if url.endswith('/query') else {**history,**override[0]}
        return httpx.Response(200,json=body,request=httpx.Request('POST',url))
    with patch.dict('os.environ',{'TAPPAY_PARTNER_KEY':'fixture-only','TAPPAY_MERCHANT_ID':'fixture-merchant','TAPPAY_ENABLED':'true','TAPPAY_ENVIRONMENT':'sandbox'}),patch('app.tappay.httpx.post',side_effect=post):
        gateway=TapPay();rows=gateway.records(order)
        ok('record list enriched from separate trade-history API',len(rows[0]['trade_history'])==2 and len(calls)==2)
        ok('original amount preserved after full refund',rows[0]['original_amount']==12000 and rows[0]['amount']==0)
        ok('capture amount read from successful capture event',capture_amount(order,rows[0])==12000)
        ok('query has no financial mutations',all(x.endswith(('/query','/trade-history')) for x in calls))
        override[0]={'currency':'901'}
        ok('numeric ISO TWD history currency normalized internally',len(gateway.records(order)[0]['trade_history'])==2)
        for changed in [{'currency':'USD'},{'rec_trade_id':'OTHER'},{'status':1}]:
            override[0]=changed
            try:gateway.records(order)
            except ProviderUnavailable:ok('reject mismatched or unavailable history '+str(next(iter(changed))))
            else:raise AssertionError('Accepted unverified history')
    print(f'{len(checks)} TapPay HTTP adapter checks passed; no external requests')


if __name__=='__main__':main()
