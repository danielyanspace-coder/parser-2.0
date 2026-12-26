"""Offline synthetic invoice QA tables (no external payment integration)."""
from alembic import op
revision='0002_invoice_lab'
down_revision='0001_fixtures'
branch_labels=None
depends_on=None

def upgrade():
    op.execute("""CREATE TABLE lab_invoices (id VARCHAR(36) PRIMARY KEY CHECK(id ~ '^sim-[0-9a-f]{32}$'), account_id VARCHAR(64) NOT NULL REFERENCES accounts(id), request_key VARCHAR(64) NOT NULL, units INTEGER NOT NULL CHECK(units IN (20,40,100)), received INTEGER NOT NULL DEFAULT 0 CHECK(received BETWEEN 0 AND 100), state VARCHAR(16) NOT NULL CHECK(state IN ('waiting','partial','expired','mismatch','credited')), created BIGINT NOT NULL, UNIQUE(account_id,request_key))""")
    op.execute('CREATE TABLE lab_events (id VARCHAR(32) PRIMARY KEY,invoice_id VARCHAR(36) NOT NULL REFERENCES lab_invoices(id),digest VARCHAR(64) NOT NULL,outcome VARCHAR(24) NOT NULL,created BIGINT NOT NULL)')
    op.execute("CREATE TABLE lab_notices (invoice_id VARCHAR(36) NOT NULL REFERENCES lab_invoices(id),kind VARCHAR(24) NOT NULL CHECK(kind IN ('credited','discrepancy')),sent BOOLEAN NOT NULL DEFAULT false,created BIGINT NOT NULL,PRIMARY KEY(invoice_id,kind))")

def downgrade():
    for name in ('lab_notices','lab_events','lab_invoices'): op.drop_table(name)
