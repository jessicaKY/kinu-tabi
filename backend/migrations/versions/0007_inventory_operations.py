"""Individual units and rental history without changing existing reservations."""
from alembic import op
from sqlalchemy import text

revision='0007_inventory_operations'
down_revision='0006_booking_services'
branch_labels=depends_on=None


def upgrade():
    op.execute('''CREATE TABLE inventory_units (
      id text PRIMARY KEY,store_id text NOT NULL REFERENCES stores(id),
      kind text NOT NULL CHECK(kind IN ('KIMONO','BELT')),resource_id text NOT NULL,
      status text NOT NULL DEFAULT 'AVAILABLE' CHECK(status IN ('AVAILABLE','RENTED','CLEANING','MAINTENANCE','INACTIVE')),
      created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP)''')
    op.execute('''CREATE TABLE unit_allocations (
      booking_no text NOT NULL REFERENCES bookings(booking_no),unit_id text NOT NULL REFERENCES inventory_units(id),
      date date NOT NULL,released boolean NOT NULL DEFAULT false,
      PRIMARY KEY(booking_no,unit_id))''')
    op.execute('CREATE UNIQUE INDEX ix_one_unit_per_day ON unit_allocations(unit_id,date) WHERE NOT released')
    op.execute('''CREATE TABLE rental_records (
      id text PRIMARY KEY,booking_no text NOT NULL UNIQUE REFERENCES bookings(booking_no),
      actor_uid text NOT NULL,unit_ids text[] NOT NULL,started_at timestamptz NOT NULL,
      returned_at timestamptz,returned_by text)''')
    op.execute('ALTER TABLE plans ADD COLUMN photography_refund_amount integer NOT NULL DEFAULT 0 CHECK(photography_refund_amount>=0 AND photography_refund_amount<=price_twd)')
    op.execute("UPDATE plans SET photography_refund_amount=3000 WHERE id='plan-outdoor'")
    op.execute('ALTER TABLE slots ADD COLUMN photography_capacity integer')
    op.execute('UPDATE slots SET photography_capacity=capacity')
    op.execute('ALTER TABLE slots ALTER COLUMN photography_capacity SET NOT NULL')
    op.execute('ALTER TABLE slots ALTER COLUMN photography_capacity SET DEFAULT 6')
    op.execute('ALTER TABLE slots ADD CHECK(photography_capacity>=0)')
    conn=op.get_bind()
    from app.operations import sync_units, allocate_units
    sync_units(conn)
    for row in conn.execute(text("SELECT * FROM bookings WHERE status IN ('CONFIRMED','CHECKED_IN','REDEEMED','RENTED') ORDER BY created_at")).mappings().all():
        allocate_units(conn,row)


def downgrade():
    raise RuntimeError('Inventory and rental history must be preserved.')
