"""Scoped member MCP credentials and an independent generation lifecycle."""
from alembic import op

revision = '0014_mcp_try_on'
down_revision = '0013_saved_looks'
branch_labels = depends_on = None


def upgrade():
    op.execute("ALTER TABLE ai_try_on.sessions ADD COLUMN source text NOT NULL DEFAULT 'WEBSITE' CHECK(source IN ('WEBSITE','MCP'))")
    op.execute("ALTER TABLE ai_try_on.jobs ADD COLUMN source text NOT NULL DEFAULT 'WEBSITE' CHECK(source IN ('WEBSITE','MCP'))")
    op.execute('DROP INDEX ai_try_on.one_active_try_on')
    op.execute("CREATE UNIQUE INDEX one_active_try_on ON ai_try_on.jobs(owner_uid,source) WHERE status IN ('QUEUED','PROCESSING','UNKNOWN')")
    op.execute('ALTER TABLE ai_try_on.jobs DROP CONSTRAINT jobs_owner_uid_request_key_key')
    op.execute('CREATE UNIQUE INDEX try_on_replay_source ON ai_try_on.jobs(owner_uid,source,request_key)')
    op.execute('''CREATE TABLE ai_try_on.mcp_daily_usage (
      owner_uid text NOT NULL,japan_date date NOT NULL,used integer NOT NULL CHECK(used BETWEEN 0 AND 3),
      PRIMARY KEY(owner_uid,japan_date))''')
    op.execute('''CREATE TABLE ai_try_on.mcp_tokens (
      owner_uid text PRIMARY KEY,token_hash text NOT NULL UNIQUE,
      created_at timestamptz NOT NULL,expires_at timestamptz NOT NULL,revoked_at timestamptz)''')


def downgrade():
    raise RuntimeError('Member credentials and generation records require an explicit retention migration.')
