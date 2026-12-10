"""Authenticated operator container CLI; no payment/refund calls or public route."""
import argparse
from datetime import datetime, timezone
import json
from types import SimpleNamespace

from app.database import get_engine
from app.sandbox_release import release_test_hold
from app.tappay import TapPay


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--order', required=True)
    p.add_argument('--hold', required=True)
    p.add_argument('--actor', required=True)
    p.add_argument('--reason', required=True)
    p.add_argument('--all-reconcilers-verified', action='store_true', required=True,
                   help='Operator verified API and payment worker use this release')
    args = p.parse_args()
    engine = get_engine()
    try:
        app = SimpleNamespace(state=SimpleNamespace(engine=engine,
            payment_gateway=TapPay('sandbox'), clock=lambda: datetime.now(timezone.utc)))
        print(json.dumps(release_test_hold(app, args.order, args.hold, args.actor, args.reason)))
    finally:
        engine.dispose()


if __name__ == '__main__':
    main()
