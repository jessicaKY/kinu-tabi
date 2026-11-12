"""Idempotent expiry marker. Effective availability already excludes expired HELD rows."""
import argparse
import time
from sqlalchemy import text
from app.database import get_engine


def expire(engine):
    with engine.begin() as conn:
        return conn.execute(text("UPDATE resource_holds SET status='EXPIRED' WHERE status='HELD' AND expires_at<=CURRENT_TIMESTAMP")).rowcount


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--loop', action='store_true')
    args = parser.parse_args()
    engine = get_engine()
    from app.cd_worker_fence import FileFence
    gate = FileFence.from_environment('hold-expiry')
    while True:
        with gate.cycle() as allowed:
            if not allowed:
                time.sleep(1)
                continue
            try:
                count = expire(engine)
                if count:
                    print(f'Expired {count} unpaid resource holds', flush=True)
            except Exception as exc:
                # Avoid logging credentials, SQL or member data.
                print('Expiry sweep failed: ' + type(exc).__name__, flush=True)
                if not args.loop:
                    raise SystemExit(1) from None
            if not args.loop:
                break
        time.sleep(30)


if __name__ == '__main__':
    main()
