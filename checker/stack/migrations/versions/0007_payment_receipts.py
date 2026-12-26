"""Separate external invoice journal, never a fixture-credit funding source."""
from alembic import op
import sqlalchemy as sa

revision='0007_payment_receipts'
down_revision='0006_notification_settings'
branch_labels=None
depends_on=None


def upgrade():
    op.create_table('payment_invoices',
        sa.Column('order_id',sa.String(128),primary_key=True),
        sa.Column('customer_ref',sa.String(64),nullable=False),
        sa.Column('provider',sa.String(16),nullable=False),sa.Column('provider_scope',sa.String(64),nullable=False),sa.Column('environment',sa.String(16),nullable=False),
        sa.Column('invoice_id',sa.String(64)),sa.Column('currency',sa.String(12),nullable=False),
        sa.Column('amount',sa.Numeric(38,18),nullable=False),sa.Column('status',sa.String(24),nullable=False),
        sa.Column('pay_url',sa.Text),sa.Column('expires_at',sa.BigInteger),
        sa.Column('created',sa.BigInteger,nullable=False),sa.Column('updated',sa.BigInteger,nullable=False),
        sa.Column('next_check',sa.BigInteger,nullable=False),
        sa.Column('last_observed',sa.BigInteger,nullable=False,server_default='0'),
        sa.Column('error_count',sa.Integer,nullable=False,server_default='0'),
        sa.Column('last_error',sa.String(48)),sa.Column('review',sa.Boolean,nullable=False,server_default='false'),
        sa.Column('review_reason',sa.String(48)),sa.Column('provider_status',sa.String(32)),
        sa.Column('refund_status',sa.String(32)),
        sa.UniqueConstraint('provider','provider_scope','invoice_id',name='payment_provider_invoice_unique'),
        sa.CheckConstraint("provider IN ('cryptobot','heleket')",name='payment_provider_valid'),
        sa.CheckConstraint("environment IN ('mainnet','testnet','merchant')",name='payment_environment_valid'),
        sa.CheckConstraint("status IN ('creating','creation_unknown','pending','paid','expired','failed','underpaid','review')",name='payment_status_valid'),
        sa.CheckConstraint('amount>0',name='payment_amount_positive'),
        sa.CheckConstraint('error_count>=0',name='payment_error_count'))
    op.create_index('payment_poll_due','payment_invoices',['next_check','order_id'])
    op.create_table('payment_ledger',
        sa.Column('order_id',sa.String(128),sa.ForeignKey('payment_invoices.order_id'),primary_key=True),
        sa.Column('kind',sa.String(16),nullable=False,server_default='deposit'),
        sa.Column('amount',sa.Numeric(38,18),nullable=False),sa.Column('currency',sa.String(12),nullable=False),
        sa.Column('paid_amount',sa.Numeric(38,18),nullable=False),
        sa.Column('fee_amount',sa.Numeric(38,18)),sa.Column('fee_currency',sa.String(12)),
        sa.Column('created',sa.BigInteger,nullable=False),
        sa.CheckConstraint("kind='deposit'",name='payment_ledger_kind'),
        sa.CheckConstraint('amount>0 AND paid_amount>=amount',name='payment_ledger_amount'),
        sa.CheckConstraint('fee_amount IS NULL OR fee_amount>=0',name='payment_ledger_fee_nonnegative'),
        sa.CheckConstraint('(fee_amount IS NULL) = (fee_currency IS NULL)',name='payment_ledger_fee_pair'))


def downgrade():
    op.drop_table('payment_ledger')
    op.drop_table('payment_invoices')
