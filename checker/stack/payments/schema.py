"""Financial receipt journal distinct from the synthetic QA ledger."""
from sqlalchemy import (Table, Column, String, BigInteger, Integer, Numeric,
                        Boolean, ForeignKey, CheckConstraint, UniqueConstraint, Index, Text)


def define_payment_tables(metadata):
    invoices=Table('payment_invoices',metadata,
        Column('order_id',String(128),primary_key=True),
        Column('customer_ref',String(64),nullable=False),
        Column('provider',String(16),nullable=False),Column('provider_scope',String(64),nullable=False),Column('environment',String(16),nullable=False),
        Column('invoice_id',String(64)),Column('currency',String(12),nullable=False),
        Column('amount',Numeric(38,18),nullable=False),
        Column('status',String(24),nullable=False),Column('pay_url',Text),
        Column('expires_at',BigInteger),Column('created',BigInteger,nullable=False),
        Column('updated',BigInteger,nullable=False),Column('next_check',BigInteger,nullable=False),
        Column('last_observed',BigInteger,nullable=False,server_default='0'),
        Column('error_count',Integer,nullable=False,server_default='0'),
        Column('last_error',String(48)),Column('review',Boolean,nullable=False,server_default='false'),
        Column('review_reason',String(48)),Column('provider_status',String(32)),
        Column('refund_status',String(32)),
        UniqueConstraint('provider','provider_scope','invoice_id',name='payment_provider_invoice_unique'),
        CheckConstraint("provider IN ('cryptobot','heleket')",name='payment_provider_valid'),
        CheckConstraint("environment IN ('mainnet','testnet','merchant')",name='payment_environment_valid'),
        CheckConstraint("status IN ('creating','creation_unknown','pending','paid','expired','failed','underpaid','review')",name='payment_status_valid'),
        CheckConstraint('amount>0',name='payment_amount_positive'),
        CheckConstraint('error_count>=0',name='payment_error_count'),
    )
    Index('payment_poll_due',invoices.c.next_check,invoices.c.order_id)
    ledger=Table('payment_ledger',metadata,
        Column('order_id',ForeignKey('payment_invoices.order_id'),primary_key=True),
        Column('kind',String(16),nullable=False,server_default='deposit'),
        Column('amount',Numeric(38,18),nullable=False),
        Column('currency',String(12),nullable=False),
        Column('paid_amount',Numeric(38,18),nullable=False),
        Column('fee_amount',Numeric(38,18)),Column('fee_currency',String(12)),
        Column('created',BigInteger,nullable=False),
        CheckConstraint("kind='deposit'",name='payment_ledger_kind'),
        CheckConstraint('amount>0 AND paid_amount>=amount',name='payment_ledger_amount'),
        CheckConstraint('fee_amount IS NULL OR fee_amount>=0',name='payment_ledger_fee_nonnegative'),
        CheckConstraint('(fee_amount IS NULL) = (fee_currency IS NULL)',name='payment_ledger_fee_pair'),
    )
    return invoices,ledger
