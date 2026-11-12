"""Read-only provider reconciliation worker: never retries pay-by-prime."""
import time
from types import SimpleNamespace
from datetime import datetime, timezone
from sqlalchemy import text
from app.database import get_engine
from app.orders import reconcile
from app.tappay import TapPay


def sweep(app):
    with app.state.engine.connect() as conn:
        ids = list(conn.execute(text("SELECT order_no FROM payment_orders WHERE payment_status IN ('PAYMENT_PENDING','AUTHORIZED','PARTIALLY_REFUNDED') AND next_check_at<=:now ORDER BY next_check_at LIMIT 100"), {'now':app.state.clock()}).scalars())
    for identifier in ids:
        try:
            reconcile(app, identifier)
        except Exception as exc:
            print('Payment reconciliation deferred: ' + type(exc).__name__, flush=True)
    from app.refunds import reconcile as reconcile_refund
    with app.state.engine.connect() as conn:
        refunds=list(conn.execute(text("SELECT id FROM refunds WHERE status IN ('PROCESSING','REVIEW_REQUIRED') AND next_check_at<=:now ORDER BY next_check_at LIMIT 100"),{'now':app.state.clock()}).scalars())
    for identifier in refunds:
        try: reconcile_refund(app,identifier)
        except Exception as exc: print('Refund reconciliation deferred: '+type(exc).__name__,flush=True)


def main():
    app = SimpleNamespace(state=SimpleNamespace(engine=get_engine(), payment_gateway=TapPay(), clock=lambda:datetime.now(timezone.utc)))
    from app.cd_worker_fence import FileFence
    gate = FileFence.from_environment('payment-reconcile')
    while True:
        with gate.cycle() as allowed:
            if not allowed:
                time.sleep(1)
                continue
            try:
                sweep(app)
            except Exception as exc:
                print('Payment sweep deferred: ' + type(exc).__name__, flush=True)
        time.sleep(15)


if __name__=='__main__':main()
