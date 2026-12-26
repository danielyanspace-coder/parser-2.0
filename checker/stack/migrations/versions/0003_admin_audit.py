"""Audit for private fixture QA dashboard."""
from alembic import op
revision='0003_admin_audit'
down_revision='0002_invoice_lab'
branch_labels=None
depends_on=None

def upgrade():
    op.execute('CREATE TABLE admin_audit (id BIGSERIAL PRIMARY KEY, actor VARCHAR(64) NOT NULL,role VARCHAR(16) NOT NULL,action VARCHAR(48) NOT NULL,target VARCHAR(128) NOT NULL,reason VARCHAR(240) NOT NULL,ip VARCHAR(64) NOT NULL,outcome VARCHAR(24) NOT NULL,created BIGINT NOT NULL)')
def downgrade(): op.drop_table('admin_audit')
