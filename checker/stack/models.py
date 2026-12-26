from sqlalchemy import (MetaData, Table, Column, String, BigInteger, Integer, Text,
                        Boolean, ForeignKey, CheckConstraint, UniqueConstraint, Index)

metadata=MetaData()
accounts=Table('accounts',metadata,Column('id',String(64),primary_key=True),
    Column('available',BigInteger,nullable=False,server_default='0'),Column('held',BigInteger,nullable=False,server_default='0'),
    Column('last_dispatch',BigInteger,nullable=False,server_default='0'),
    Column('blocked',Boolean,nullable=False,server_default='false'),Column('batch_limit',Integer,nullable=True),
    CheckConstraint('batch_limit BETWEEN 1 AND 5',name='account_batch_limit'),
    CheckConstraint("id ~ '^test-[A-Za-z0-9]{1,59}$'"),CheckConstraint('available>=0'),CheckConstraint('held>=0'))
settings=Table('settings',metadata,Column('key',String(32),primary_key=True),Column('value',Integer,nullable=False))
batches=Table('batches',metadata,Column('id',String(32),primary_key=True),Column('account_id',ForeignKey('accounts.id'),nullable=False),
    Column('request_key',String(64),nullable=False),Column('created',BigInteger,nullable=False),UniqueConstraint('account_id','request_key'))
tasks=Table('tasks',metadata,Column('id',BigInteger,primary_key=True,autoincrement=True),Column('batch_id',ForeignKey('batches.id'),nullable=False),
    Column('position',Integer,nullable=False),Column('fixture',String(32),nullable=False),Column('price',BigInteger,nullable=False),
    Column('state',String(16),nullable=False),Column('result',String(16)),Column('lease',String(32)),Column('expires',BigInteger),
    Column('attempts',Integer,nullable=False,server_default='0'),Column('finished',BigInteger),
    UniqueConstraint('batch_id','position'),CheckConstraint('price>0'),
    CheckConstraint("fixture IN ('fixture-alpha','fixture-beta','fixture-gamma','fixture-delta','fixture-epsilon')"),
    CheckConstraint("state IN ('queued','running','done')"),CheckConstraint("result IN ('OK','RISK','UNAVAILABLE')"),
    CheckConstraint("(state='running') = (lease IS NOT NULL AND expires IS NOT NULL)"),CheckConstraint("(state='done') = (result IS NOT NULL)"))
Index('tasks_queue',tasks.c.state,tasks.c.id)
ledger=Table('ledger',metadata,Column('id',BigInteger,primary_key=True,autoincrement=True),Column('account_id',ForeignKey('accounts.id'),nullable=False),
    Column('key',String(100),nullable=False,unique=True),Column('kind',String(24),nullable=False),Column('available_delta',BigInteger,nullable=False),
    Column('held_delta',BigInteger,nullable=False),Column('reason',Text,nullable=False),Column('created',BigInteger,nullable=False))
outbox=Table('outbox',metadata,Column('id',BigInteger,primary_key=True,autoincrement=True),Column('task_id',ForeignKey('tasks.id'),nullable=False),
    Column('kind',String(16),nullable=False),Column('sent',Boolean,nullable=False,server_default='false'),CheckConstraint("kind IN ('wake','dead')"))
Index('outbox_pending',outbox.c.sent,outbox.c.id)

# Only the disposable invoice-state test harness uses these tables.
lab_invoices=Table('lab_invoices',metadata,Column('id',String(36),primary_key=True),Column('account_id',ForeignKey('accounts.id'),nullable=False),
    Column('request_key',String(64),nullable=False),Column('units',Integer,nullable=False),Column('received',Integer,nullable=False,server_default='0'),
    Column('state',String(16),nullable=False),Column('created',BigInteger,nullable=False),UniqueConstraint('account_id','request_key'),
    CheckConstraint("id ~ '^sim-[0-9a-f]{32}$'"),CheckConstraint('units IN (20,40,100)'),CheckConstraint('received BETWEEN 0 AND 100'),
    CheckConstraint("state IN ('waiting','partial','expired','mismatch','credited')"))
lab_events=Table('lab_events',metadata,Column('id',String(32),primary_key=True),Column('invoice_id',ForeignKey('lab_invoices.id'),nullable=False),
    Column('digest',String(64),nullable=False),Column('outcome',String(24),nullable=False),Column('created',BigInteger,nullable=False))
lab_notices=Table('lab_notices',metadata,Column('invoice_id',ForeignKey('lab_invoices.id'),primary_key=True),Column('kind',String(24),primary_key=True),
    Column('sent',Boolean,nullable=False,server_default='false'),Column('created',BigInteger,nullable=False),CheckConstraint("kind IN ('credited','discrepancy')"))

admin_audit=Table('admin_audit',metadata,Column('id',BigInteger,primary_key=True,autoincrement=True),Column('actor',String(64),nullable=False),
    Column('role',String(16),nullable=False),Column('action',String(48),nullable=False),Column('target',String(128),nullable=False),
    Column('reason',String(240),nullable=False),Column('ip',String(64),nullable=False),Column('outcome',String(24),nullable=False),Column('created',BigInteger,nullable=False))
admin_audit.append_column(Column('ip_ciphertext',Text,nullable=True))

tasks.append_column(Column('available_at',BigInteger,nullable=False,server_default='0'))
notification_outbox=Table('notification_outbox',metadata,
    Column('id',BigInteger,primary_key=True,autoincrement=True),
    Column('dedupe_key',String(100),nullable=False,unique=True),
    Column('code',String(32),nullable=False),Column('severity',String(16),nullable=False),
    Column('message',Text,nullable=False),Column('state',String(16),nullable=False),
    Column('attempts',Integer,nullable=False,server_default='0'),
    Column('available_at',BigInteger,nullable=False),Column('lease',String(32)),
    Column('lease_until',BigInteger),Column('created',BigInteger,nullable=False),
    Column('finished',BigInteger),Column('last_error',String(32)),
    CheckConstraint("state IN ('pending','sending','sent','dead','local','suppressed')",name='notification_state'),
    CheckConstraint("(state='sending') = (lease IS NOT NULL AND lease_until IS NOT NULL)",name='notification_lease'),
    CheckConstraint('attempts>=0',name='notification_attempts'))
Index('notification_ready',notification_outbox.c.state,notification_outbox.c.available_at,notification_outbox.c.id)

# Separate monetary receipt journal; no foreign key to fixture accounts or ledger.
from .payments.schema import define_payment_tables
payment_invoices,payment_ledger=define_payment_tables(metadata)
