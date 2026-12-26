"""One bounded reconciliation cycle for an optional operator-controlled scheduler."""
import argparse
import asyncio
import json
from ..runtime import resources
from .config import build_service
from .base import PaymentError
from ..notifications import NotificationOutbox,NotificationSink
from ..telemetry import Alert,LocalSink


async def run(limit):
    store,redis,streams,_=resources()
    service=None
    try:
        async def alert():
            # CLI deliberately does not instantiate a Telegram bot. The running
            # monitor's dispatcher sends if configured; otherwise keep it local.
            try: configured=(await redis.get(streams.prefix+':notification_transport'))=='telegram'
            except Exception: configured=False
            sink=NotificationSink(NotificationOutbox(store),LocalSink(redis,streams.prefix),object() if configured else None)
            await sink.send(Alert('ledger_mismatch','critical','External receipt reconciliation requires review.'))
        service=await build_service(store,alert=alert)
        if service is None: raise PaymentError('external_payments_disabled')
        print(json.dumps(await service.reconcile(limit=limit)))
    finally:
        if service: await service.close()
        await redis.aclose();await store.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--limit',type=int,default=20,choices=range(1,51))
    args=parser.parse_args()
    try: asyncio.run(run(args.limit))
    except PaymentError as exc: raise SystemExit(str(exc)) from None
