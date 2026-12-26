"""Restrictive fixture admission controls and account suspension."""
from alembic import op
import sqlalchemy as sa

revision = '0005_account_controls'
down_revision = '0004_audit_privacy'
branch_labels = None
depends_on = None

def upgrade():
    op.add_column('accounts', sa.Column('blocked', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column('accounts', sa.Column('batch_limit', sa.Integer(), nullable=True))
    op.create_check_constraint('account_batch_limit', 'accounts', 'batch_limit BETWEEN 1 AND 5')
    op.execute("INSERT INTO settings(key,value) VALUES ('maintenance',0),('max_batch',5),('max_running',2)")

def downgrade():
    op.execute("DELETE FROM settings WHERE key IN ('maintenance','max_batch','max_running')")
    op.drop_constraint('account_batch_limit','accounts',type_='check')
    op.drop_column('accounts','batch_limit')
    op.drop_column('accounts','blocked')
