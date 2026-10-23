"""Member-owned durable outfits; generated media has an independent lifecycle."""
from alembic import op

revision = '0013_saved_looks'
down_revision = '0012_catalog_previews'
branch_labels = depends_on = None


def upgrade():
    op.execute('''CREATE TABLE saved_looks (
      id text PRIMARY KEY, owner_uid text NOT NULL, payload jsonb NOT NULL,
      fingerprint text NOT NULL, saved_total integer NOT NULL CHECK(saved_total>=0),
      created_at timestamptz NOT NULL, deleted_at timestamptz)''')
    op.execute('CREATE UNIQUE INDEX saved_look_selection ON saved_looks(owner_uid,fingerprint) WHERE deleted_at IS NULL')
    op.execute('CREATE INDEX saved_look_owner ON saved_looks(owner_uid,created_at)')
    op.execute('''CREATE TABLE saved_look_requests (
      owner_uid text NOT NULL, request_key text NOT NULL, request_hash text NOT NULL,
      look_id text NOT NULL REFERENCES saved_looks(id), PRIMARY KEY(owner_uid,request_key))''')


def downgrade():
    raise RuntimeError('Member collections require an explicit retention migration.')
