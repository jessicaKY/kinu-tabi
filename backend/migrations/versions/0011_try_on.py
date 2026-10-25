"""Private member photos, durable generation jobs and daily quota.

Keep the AI domain in its own schema; existing catalog and booking IDs,
inventory and transaction records are not rewritten.
"""
from alembic import op

revision = '0011_try_on'
down_revision = '0010_captured_amount'
branch_labels = depends_on = None


def upgrade():
    op.execute('CREATE SCHEMA ai_try_on')
    op.execute('''CREATE TABLE ai_try_on.sessions (
      id text PRIMARY KEY, owner_uid text NOT NULL, plan_id text NOT NULL,
      participant_id text NOT NULL, role text NOT NULL CHECK(role IN ('MALE','FEMALE')),
      consent_version text NOT NULL, created_at timestamptz NOT NULL)''')
    op.execute('''CREATE TABLE ai_try_on.photos (
      id text PRIMARY KEY, session_id text NOT NULL REFERENCES ai_try_on.sessions(id),
      owner_uid text NOT NULL, status text NOT NULL CHECK(status IN ('PENDING','UPLOADED','READY','DELETED')),
      declared_size integer NOT NULL CHECK(declared_size>0 AND declared_size<=10485760),
      created_at timestamptz NOT NULL, upload_expires_at timestamptz NOT NULL,
      mime_type text, updated_at timestamptz NOT NULL)''')
    op.execute('''CREATE TABLE ai_try_on.jobs (
      id text PRIMARY KEY, owner_uid text NOT NULL,
      session_id text NOT NULL REFERENCES ai_try_on.sessions(id),
      photo_id text NOT NULL REFERENCES ai_try_on.photos(id), kimono_id text NOT NULL,
      request_key text NOT NULL, request_hash text NOT NULL,
      status text NOT NULL CHECK(status IN ('QUEUED','PROCESSING','SUCCEEDED','FAILED','UNKNOWN','CANCELLED','EXPIRED','DELETED')),
      created_at timestamptz NOT NULL, started_at timestamptz, completed_at timestamptz,
      expires_at timestamptz NOT NULL, error_code text, message text, mime_type text,
      UNIQUE(owner_uid,request_key))''')
    op.execute("CREATE UNIQUE INDEX one_active_try_on ON ai_try_on.jobs(owner_uid) WHERE status IN ('QUEUED','PROCESSING','UNKNOWN')")
    op.execute('CREATE INDEX try_on_queue ON ai_try_on.jobs(status,created_at)')
    op.execute('CREATE INDEX try_on_photo_owner ON ai_try_on.photos(owner_uid,session_id)')
    op.execute('CREATE INDEX try_on_job_owner ON ai_try_on.jobs(owner_uid,created_at)')
    op.execute('''CREATE TABLE ai_try_on.daily_usage (
      owner_uid text NOT NULL, japan_date date NOT NULL,
      used integer NOT NULL CHECK(used BETWEEN 0 AND 5), PRIMARY KEY(owner_uid,japan_date))''')


def downgrade():
    raise RuntimeError('Member image and usage records require an explicit retention migration.')
