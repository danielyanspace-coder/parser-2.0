from sqlalchemy import (MetaData, Table, Column, String, BigInteger, Integer, Text,
                        Boolean, ForeignKey, CheckConstraint, UniqueConstraint, Index)

metadata=MetaData()
accounts=Table('accounts',metadata,Column('id',String(64),primary_key=True),
    Column('available',BigInteger,nullable=False,server_default='0'),Column('held',BigInteger,nullable=False,server_default='0'),
    Column('last_dispatch',BigInteger,nullable=False,server_default='0'),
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
