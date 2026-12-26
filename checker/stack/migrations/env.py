import asyncio,os
from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine
from checker.stack.models import metadata

def migrate(connection):
    context.configure(connection=connection,target_metadata=metadata)
    with context.begin_transaction(): context.run_migrations()

async def online():
    engine=create_async_engine(os.environ['CHECKER_PG_URL'])
    try:
        async with engine.connect() as conn: await conn.run_sync(migrate)
    finally: await engine.dispose()

if context.is_offline_mode():
    context.configure(url=os.environ['CHECKER_PG_URL'],target_metadata=metadata,literal_binds=True,dialect_opts={'paramstyle':'named'})
    with context.begin_transaction(): context.run_migrations()
else: asyncio.run(online())
