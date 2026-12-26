"""Initial immutable QA schema."""
from alembic import op
revision='0001_fixtures'
down_revision=None
branch_labels=None
depends_on=None

def upgrade():
    statements=[
        "CREATE SEQUENCE fixture_dispatch_seq",
        "CREATE TABLE accounts (id VARCHAR(64) PRIMARY KEY CHECK(id ~ '^test-[A-Za-z0-9]{1,59}$'), available BIGINT NOT NULL DEFAULT 0 CHECK(available>=0), held BIGINT NOT NULL DEFAULT 0 CHECK(held>=0), last_dispatch BIGINT NOT NULL DEFAULT 0)",
        "CREATE TABLE settings (key VARCHAR(32) PRIMARY KEY, value INTEGER NOT NULL)",
        "INSERT INTO settings VALUES ('price',20),('paused',0)",
        "CREATE TABLE batches (id VARCHAR(32) PRIMARY KEY, account_id VARCHAR(64) NOT NULL REFERENCES accounts(id), request_key VARCHAR(64) NOT NULL, created BIGINT NOT NULL, UNIQUE(account_id,request_key))",
        """CREATE TABLE tasks (id BIGSERIAL PRIMARY KEY,batch_id VARCHAR(32) NOT NULL REFERENCES batches(id),position INTEGER NOT NULL,fixture VARCHAR(32) NOT NULL CHECK(fixture IN ('fixture-alpha','fixture-beta','fixture-gamma','fixture-delta','fixture-epsilon')),price BIGINT NOT NULL CHECK(price>0),state VARCHAR(16) NOT NULL CHECK(state IN ('queued','running','done')),result VARCHAR(16) CHECK(result IN ('OK','RISK','UNAVAILABLE')),lease VARCHAR(32),expires BIGINT,attempts INTEGER NOT NULL DEFAULT 0,finished BIGINT,UNIQUE(batch_id,position),CHECK((state='running')=(lease IS NOT NULL AND expires IS NOT NULL)),CHECK((state='done')=(result IS NOT NULL)))""",
        "CREATE INDEX tasks_queue ON tasks(state,id)",
        "CREATE TABLE ledger (id BIGSERIAL PRIMARY KEY,account_id VARCHAR(64) NOT NULL REFERENCES accounts(id),key VARCHAR(100) UNIQUE NOT NULL,kind VARCHAR(24) NOT NULL,available_delta BIGINT NOT NULL,held_delta BIGINT NOT NULL,reason TEXT NOT NULL,created BIGINT NOT NULL)",
        "CREATE TABLE outbox (id BIGSERIAL PRIMARY KEY,task_id BIGINT NOT NULL REFERENCES tasks(id),kind VARCHAR(16) NOT NULL CHECK(kind IN ('wake','dead')),sent BOOLEAN NOT NULL DEFAULT false)",
        "CREATE INDEX outbox_pending ON outbox(sent,id)",
    ]
    for sql in statements: op.execute(sql)

def downgrade():
    for table in ('outbox','ledger','tasks','batches','settings','accounts'): op.drop_table(table)
    op.execute('DROP SEQUENCE fixture_dispatch_seq')
