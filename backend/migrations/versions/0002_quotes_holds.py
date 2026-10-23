"""Owner-scoped drafts, immutable quotes and atomic daily resource holds."""
from alembic import op

revision = '0002_quotes_holds'
down_revision = '0001_catalog_inventory_slots'
branch_labels = depends_on = None


def upgrade():
    op.execute('''CREATE TABLE booking_drafts (
      id text PRIMARY KEY, owner_uid text NOT NULL,
      version integer NOT NULL CHECK(version > 0), payload jsonb NOT NULL,
      create_key text NOT NULL, create_hash text NOT NULL,
      created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL,
      UNIQUE(owner_uid, create_key))''')
    op.execute('''CREATE TABLE pricing_quotes (
      id text PRIMARY KEY, owner_uid text NOT NULL,
      draft_id text NOT NULL REFERENCES booking_drafts(id), draft_version integer NOT NULL,
      snapshot jsonb NOT NULL, total integer NOT NULL CHECK(total >= 0),
      line_items jsonb NOT NULL, created_at timestamptz NOT NULL, expires_at timestamptz NOT NULL,
      CHECK(expires_at > created_at))''')
    op.execute('''CREATE TABLE resource_holds (
      id text PRIMARY KEY, owner_uid text NOT NULL,
      draft_id text NOT NULL REFERENCES booking_drafts(id),
      quote_id text NOT NULL UNIQUE REFERENCES pricing_quotes(id),
      store_id text NOT NULL REFERENCES stores(id), date date NOT NULL,
      slot_id text NOT NULL REFERENCES slots(id), party_size smallint NOT NULL CHECK(party_size BETWEEN 1 AND 3),
      status text NOT NULL CHECK(status IN ('HELD','EXPIRED','RELEASED','PAYMENT_PENDING','CONFIRMED')),
      request_key text NOT NULL, request_hash text NOT NULL,
      created_at timestamptz NOT NULL, expires_at timestamptz NOT NULL,
      CHECK(expires_at > created_at), UNIQUE(owner_uid,request_key))''')
    op.execute('''CREATE TABLE hold_items (
      hold_id text NOT NULL REFERENCES resource_holds(id),
      kind text NOT NULL CHECK(kind IN ('KIMONO','BELT')),
      resource_id text NOT NULL, quantity smallint NOT NULL CHECK(quantity BETWEEN 1 AND 3),
      PRIMARY KEY(hold_id,kind,resource_id))''')
    op.execute('CREATE INDEX ix_holds_store_date ON resource_holds(store_id,date,status)')
    op.execute('CREATE INDEX ix_holds_expiry ON resource_holds(expires_at) WHERE status=\'HELD\'')
    op.execute('CREATE INDEX ix_quotes_draft ON pricing_quotes(draft_id)')


def downgrade():
    for name in ('hold_items','resource_holds','pricing_quotes','booking_drafts'):
        op.drop_table(name)
