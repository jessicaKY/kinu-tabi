"""Member-facing booking information and protected dynamic-ticket links."""
from copy import deepcopy
import unittest
from unittest.mock import patch
from app.notifications import build_message


class ContentTests(unittest.TestCase):
    def setUp(self):
        self.env=patch.dict('os.environ',{'SMTP_FROM':'fixture@example.invalid','WEB_BASE_URL':'https://fixture.example.invalid/'})
        self.env.start();self.addCleanup(self.env.stop)
        self.job={'id':1,'event_key':'fixture','kind':'BOOKING_CONFIRMED','recipient':'fixture@example.invalid','payload':{
            'bookingNo':'KB-FIXTURE','storeName':'淺草店','storeAddress':'測試地址','planName':'情侶方案',
            'startTime':'2026-10-26T10:00:00+09:00','total':22300,'guests':[
                {'role':'FEMALE','kimonoName':'白底紫玫瑰和服','beltName':'造型腰帶'},
                {'role':'MALE','kimonoName':'深藍男款','beltName':None}],
            'lineItems':[{'label':'情侶方案','amount':22000},{'label':'腰帶','amount':300}]}}
    def test_confirmation_has_full_selection_and_dynamic_ticket_entry(self):
        content=build_message(self.job).get_content()
        for value in ['KB-FIXTURE','淺草店','測試地址','情侶方案','NT$22,300','白底紫玫瑰和服','造型腰帶','深藍男款','無配件','2026-10-26T10:30:00+09:00','https://fixture.example.invalid/bookings/KB-FIXTURE?ticket=1','須登入預約本人帳號','每5分鐘更新']:
            self.assertIn(value,content)
        self.assertNotIn('qrPayload',content)
    def test_cancelled_refund_and_failed_messages_never_offer_valid_ticket(self):
        for kind in ['BOOKING_CANCELLED','WEATHER_CANCELLED','REFUND_SUCCEEDED','REFUND_FAILED','BOOKING_FAILED']:
            job=deepcopy(self.job);job['kind']=kind;job['payload']['refundAmount']=3000
            content=build_message(job).get_content()
            self.assertNotIn('?ticket=1',content);self.assertIn('NT$3,000',content)
    def test_synthetic_notification_cannot_offer_a_fake_ticket(self):
        self.job['payload'].update({'bookingNo':None,'orderNo':'MAIL-TEST','acceptanceTest':True})
        message=build_message(self.job)
        self.assertIn('[驗收測試]',message['Subject']);self.assertIn('沒有有效預約及可核銷QR',message.get_content())
        self.assertNotIn('?ticket=1',message.get_content())
    def test_legacy_booking_without_new_address_field_still_renders(self):
        del self.job['payload']['storeAddress']
        self.assertIn('KB-FIXTURE?ticket=1',build_message(self.job).get_content())


if __name__=='__main__':unittest.main()
