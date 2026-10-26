"""SMTP outbox. Missing configuration never becomes a fake delivered email."""
from datetime import datetime,timedelta,timezone
from email.message import EmailMessage
import os
import hashlib
import smtplib
import ssl
from sqlalchemy import text


def message_id(job):
    suffix = ('-test-'+hashlib.sha256(job['event_key'].encode()).hexdigest()[:20]) if job['payload'].get('acceptanceTest') is True else ''
    return f"<kinu-notification-{job['id']}{suffix}@kinu-tabi.local>"


def configured():
    return all(os.environ.get(k) for k in ('SMTP_HOST','SMTP_FROM','SMTP_USER','SMTP_PASSWORD'))


def build_message(job):
    value=job['payload'];message=EmailMessage()
    labels={'BOOKING_CONFIRMED':'預約成立','BOOKING_FAILED':'無法成立預約，待全額退款','BOOKING_CANCELLED':'預約已取消','WEATHER_CANCELLED':'室外攝影取消','REFUND_SUCCEEDED':'退款結果已確認','REFUND_FAILED':'退款未成功，待處理'}
    message['Subject']=('[驗收測試] ' if value.get('acceptanceTest') is True else '')+'KINU TABI · '+labels.get(job['kind'],'預約狀態更新')
    message['From']=os.environ['SMTP_FROM'];message['To']=job['recipient']
    # Stable ID aids receiver deduplication; uncertain DATA acknowledgement is never auto-resubmitted.
    message['Message-ID']=message_id(job)
    base=os.environ.get('WEB_BASE_URL','http://127.0.0.1:5173').rstrip('/')
    lines=[labels.get(job['kind'],'預約狀態更新'),f"預約／付款編號：{value.get('bookingNo') or value.get('orderNo')}",
      f"門市：{value['storeName']}",f"日本當地時間：{value['startTime']}",f"人數：{len(value['guests'])}",
      f"訂單總額：NT${value['total']:,}",f"我的預約：{base}/bookings"+(f"/{value['bookingNo']}" if value.get('bookingNo') else '')]
    if value.get('storeAddress'):lines.append('門市地址：'+value['storeAddress'])
    if value.get('planName'):lines.append('方案：'+value['planName'])
    for index, guest in enumerate(value['guests'], 1):
        outfit=guest.get('kimonoName') or '請於會員預約詳情查看'
        belt='無配件' if guest.get('role')=='MALE' else guest.get('beltName') or '基本腰帶，未加購'
        lines.append(f'旅客 {index}：{outfit}／統一尺寸／{belt}')
    if job['kind']=='BOOKING_CONFIRMED' and value.get('bookingNo'):
        ticket=base+'/bookings/'+value['bookingNo']+'?ticket=1'
        lines.extend(['', '查看預約與 QR 票券（須登入預約本人帳號）：'+ticket,
                      'QR 每5分鐘更新，請於到店時開啟此連結；票券僅可核銷一次，請勿使用舊截圖。'])
        try:
            deadline=datetime.fromisoformat(value['startTime'])+timedelta(minutes=30)
            lines.append('報到截止：'+deadline.isoformat()+'（日本當地時間，含截止界線）')
        except (ValueError,TypeError):pass
    if value.get('acceptanceTest') is True:
        lines.append('本信為虛構通知驗收，沒有有效預約及可核銷QR票券。')
    for item in value.get('lineItems',[]):lines.append(f"{item['label']}：NT${item['amount']:,}")
    if 'refundAmount' in value:lines.append(f"本次退款金額：NT${value['refundAmount']:,}")
    if 'reason' in value:lines.append('原因：'+value['reason'])
    lines.append('請以會員中心顯示的付款、退款及票券狀態為準。本人於日本場次開始後30分鐘含界線前至指定門市報到。')
    message.set_content('\n'.join(lines))
    return message


def sweep(engine,now):
    if not configured(): return
    with engine.begin() as conn:
        conn.execute(text("UPDATE notification_jobs SET status='REVIEW_REQUIRED' WHERE status='SENDING' AND next_attempt_at<:now"),{'now':now})
        job=conn.execute(text("""SELECT * FROM notification_jobs WHERE status='PENDING' AND next_attempt_at<=:now
          ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED"""),{'now':now}).mappings().first()
        if not job: return
        job=dict(job)
        conn.execute(text("UPDATE notification_jobs SET status='SENDING',attempts=attempts+1,next_attempt_at=:next WHERE id=:id"),{'id':job['id'],'next':now+timedelta(minutes=10)})
    message=build_message(job)

    phase='CONNECT'
    try:
        port=int(os.environ.get('SMTP_PORT','587'))
        cls=smtplib.SMTP_SSL if port==465 else smtplib.SMTP
        kwargs={'timeout':15}
        if port==465:kwargs['context']=ssl.create_default_context()
        with cls(os.environ['SMTP_HOST'],port,**kwargs) as smtp:
            if port!=465:smtp.starttls(context=ssl.create_default_context())
            smtp.login(os.environ['SMTP_USER'],os.environ['SMTP_PASSWORD'])
            phase='DATA'
            refused=smtp.send_message(message)
            if refused:raise smtplib.SMTPRecipientsRefused(refused)
        status='SENT'
    except (OSError,smtplib.SMTPException,ValueError):
        status='PENDING' if phase=='CONNECT' and job['attempts']<4 else 'REVIEW_REQUIRED'
    with engine.begin() as conn:
        conn.execute(text('UPDATE notification_jobs SET status=:status,sent_at=:sent,next_attempt_at=:next WHERE id=:id'),
          {'id':job['id'],'status':status,'sent':now if status=='SENT' else None,'next':now+timedelta(minutes=5)})
