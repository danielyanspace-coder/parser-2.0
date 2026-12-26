"""Durable private admin notifications and bounded runtime settings."""
from alembic import op
import sqlalchemy as sa

revision = '0006_notification_settings'
down_revision = '0005_account_controls'
branch_labels = None
depends_on = None

# Frozen migration values, independent of future runtime defaults.
VALUES = {
    'credit_min': 1, 'credit_max': 100000, 'per_user_running': 1,
    'provider_timeout_ms': 2000, 'task_timeout_ms': 30000, 'captcha_timeout_ms': 10000,
    'task_retry_attempts': 3, 'task_retry_base_ms': 1000, 'task_retry_max_ms': 30000,
    'notify_retry_attempts': 5, 'notify_retry_base_ms': 5000, 'notify_retry_max_ms': 300000,
    **{'notify_' + code: 1 for code in (
        'postgres_down', 'redis_down', 'fixture_provider_down', 'queue_capacity',
        'error_surge', 'ledger_mismatch', 'fixture_burst', 'worker_missing', 'host_load',
        'retention_error', 'daily_qa_report',
    )},
}


def upgrade():
    op.bulk_insert(sa.table('settings', sa.column('key', sa.String), sa.column('value', sa.Integer)),
                   [{'key': k, 'value': v} for k, v in VALUES.items()])
    op.add_column('tasks', sa.Column('available_at', sa.BigInteger(), nullable=False, server_default='0'))
    op.create_table(
        'notification_outbox',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('dedupe_key', sa.String(100), nullable=False, unique=True),
        sa.Column('code', sa.String(32), nullable=False),
        sa.Column('severity', sa.String(16), nullable=False),
        sa.Column('message', sa.Text(), nullable=False),
        sa.Column('state', sa.String(16), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('available_at', sa.BigInteger(), nullable=False),
        sa.Column('lease', sa.String(32)),
        sa.Column('lease_until', sa.BigInteger()),
        sa.Column('created', sa.BigInteger(), nullable=False),
        sa.Column('finished', sa.BigInteger()),
        sa.Column('last_error', sa.String(32)),
        sa.CheckConstraint("state IN ('pending','sending','sent','dead','local','suppressed')", name='notification_state'),
        sa.CheckConstraint("(state='sending') = (lease IS NOT NULL AND lease_until IS NOT NULL)", name='notification_lease'),
        sa.CheckConstraint('attempts>=0', name='notification_attempts'),
    )
    op.create_index('notification_ready', 'notification_outbox', ['state', 'available_at', 'id'])


def downgrade():
    op.drop_table('notification_outbox')
    op.drop_column('tasks', 'available_at')
    op.execute(sa.text("DELETE FROM settings WHERE key IN (" + ",".join("'" + k + "'" for k in VALUES) + ")"))
