"""Member profiles and irreversible deletion journal, separate from business rows."""
from alembic import op
revision='0008_member_profiles'
down_revision='0007_inventory_operations'
branch_labels=depends_on=None

def upgrade():
    op.execute('CREATE UNIQUE INDEX ix_unfulfilled_order_refund ON refunds(order_no) WHERE booking_no IS NULL')
    op.execute('''CREATE TABLE member_profiles (
      uid text PRIMARY KEY,email text NOT NULL,email_verified boolean NOT NULL,
      created_at timestamptz NOT NULL,updated_at timestamptz NOT NULL)''')
    op.execute('''CREATE TABLE account_deletions (
      uid text PRIMARY KEY,id text NOT NULL UNIQUE,status text NOT NULL CHECK(status IN ('REQUESTED','FIREBASE_PENDING','COMPLETED')),
      requested_at timestamptz NOT NULL,completed_at timestamptz,backup_deadline timestamptz NOT NULL)''')

def downgrade():
    raise RuntimeError('Deletion journal must survive restores and migration changes.')
