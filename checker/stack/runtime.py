import asyncio,os,signal
from redis.asyncio import Redis
from .db import PGStore
from .streams import Streams,Worker
from .settings import Controls

def resources():
    store=PGStore(os.environ['CHECKER_PG_URL']); redis=Redis.from_url(os.environ['CHECKER_REDIS_URL'],decode_responses=True,socket_connect_timeout=3,socket_timeout=5)
    return store,redis,Streams(redis),Controls(redis)

async def worker_main():
    store,redis,streams,_=resources(); stop=asyncio.Event(); loop=asyncio.get_running_loop()
    for sig in (signal.SIGINT,signal.SIGTERM): loop.add_signal_handler(sig,stop.set)
    try:
        await streams.setup()
        async with asyncio.TaskGroup() as group:
            for _ in range(2): group.create_task(Worker(store,streams,os.getenv('CHECKER_MODE','stub')).run(stop))
    finally: await redis.aclose(); await store.close()

async def bot_main():
    from aiogram import Bot
    from ..telegram.app import make_dispatcher
    from ..telegram.config import Config
    from ..telegram.controller import Controller
    from .service import PGTestService
    config=Config.from_env(); store,redis,streams,controls=resources()
    try:
        service=PGTestService(store,config,streams,controls); dispatcher=make_dispatcher(service,Controller(service,wait_seconds=config.wait_seconds))
        async with Bot(config.token) as bot:
            await dispatcher.start_polling(bot,allowed_updates=['message','callback_query'],close_bot_session=False,tasks_concurrency_limit=10)
    finally: await redis.aclose(); await store.close()

async def monitor_main():
    from .telemetry import Monitor,LocalSink
    from .notifications import NotificationOutbox,NotificationSink,NotificationDispatcher,TelegramTransport
    store,redis,streams,_=resources(); stop=asyncio.Event(); loop=asyncio.get_running_loop()
    for sig in (signal.SIGINT,signal.SIGTERM): loop.add_signal_handler(sig,stop.set)
    transport=TelegramTransport.from_env()
    payments=None
    try:
        box=NotificationOutbox(store)
        sink=NotificationSink(box,LocalSink(redis,streams.prefix),transport)
        monitor=Monitor(store,redis,streams,sink,retention_days=int(os.getenv('CHECKER_RETENTION_DAYS','90')))
        dispatcher=NotificationDispatcher(box,transport,redis,streams.prefix)
        from .payments.config import build_service
        from .payments.base import PaymentError
        from .telemetry import Alert
        async def payment_alert():
            await monitor.send(Alert('ledger_mismatch','critical','External receipt reconciliation requires review.'))
        try: payments=await build_service(store,alert=payment_alert)
        except PaymentError:
            import logging
            logging.getLogger('fixture-monitor').warning('External payment configuration disabled; check local settings')
        async with asyncio.TaskGroup() as group:
            group.create_task(monitor.run(stop))
            group.create_task(dispatcher.run(stop))
            if payments: group.create_task(payments.run(stop))
    finally:
        if payments: await payments.close()
        if transport: await transport.close()
        await redis.aclose(); await store.close()

if __name__=='__main__':
    import sys
    if len(sys.argv)!=2 or sys.argv[1] not in ('worker','bot','monitor'): raise SystemExit('worker, bot or monitor')
    asyncio.run({'worker':worker_main,'bot':bot_main,'monitor':monitor_main}[sys.argv[1]]())
