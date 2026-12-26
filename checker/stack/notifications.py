"""One private Telegram destination; durable at-least-once delivery of QA alerts."""
import asyncio
import logging
import os
import uuid
from collections import OrderedDict
from .db import execute, one, rows, now, settings_tx
from .policies import ALERT_CODES, backoff_ms

log = logging.getLogger('fixture-monitor')
LEASE_MS = 60000
SEND_TIMEOUT = 15


class NotificationOutbox:
    def __init__(self, store):
        self.store = store

    async def enqueue(self, event, key, configured):
        if event.code not in ALERT_CODES:
            raise ValueError('unknown notification type')
        async with self.store.engine.begin() as c:
            settings = await settings_tx(c)
            if not settings['notify_' + event.code]:
                return False
            t = now()
            row = await one(c, """INSERT INTO notification_outbox
                (dedupe_key,code,severity,message,state,available_at,created,finished)
                VALUES (:key,:code,:severity,:message,:state,:t,:t,:finished)
                ON CONFLICT(dedupe_key) DO NOTHING RETURNING id""",
                key=key, code=event.code, severity=event.severity,
                message=event.message[:2000], state='pending' if configured else 'local',
                t=t, finished=None if configured else t)
            return row is not None

    async def claim(self, t=None):
        t = now() if t is None else t
        async with self.store.engine.begin() as c:
            policy = await settings_tx(c)
            # Recover expired sends; attempts were persisted before I/O, so a crash
            # cannot create unbounded retries. Pending work observes new policy.
            await execute(c, """UPDATE notification_outbox SET state='dead',lease=NULL,
                lease_until=NULL,finished=:t,last_error='attempt_limit' WHERE
                (state='pending' OR (state='sending' AND lease_until<=:t))
                AND attempts>=:lim""", t=t, lim=policy['notify_retry_attempts'])
            for code in ALERT_CODES:
                if not policy['notify_' + code]:
                    await execute(c, """UPDATE notification_outbox SET state='suppressed',
                        lease=NULL,lease_until=NULL,finished=:t WHERE code=:code AND
                        (state='pending' OR (state='sending' AND lease_until<=:t))""", t=t, code=code)
            r = await one(c, """SELECT * FROM notification_outbox
                WHERE (state='pending' AND available_at<=:t)
                   OR (state='sending' AND lease_until<=:t)
                ORDER BY available_at,id LIMIT 1 FOR UPDATE SKIP LOCKED""", t=t)
            if r is None:
                return None
            lease = uuid.uuid4().hex
            return dict(await one(c, """UPDATE notification_outbox SET state='sending',
                lease=:lease,lease_until=:until,attempts=attempts+1 WHERE id=:id RETURNING *""",
                id=r['id'], lease=lease, until=t+LEASE_MS))

    async def complete(self, item, *, failure=None, retry_after=0, t=None):
        t = now() if t is None else t
        async with self.store.engine.begin() as c:
            p = await settings_tx(c)
            if failure is None:
                state, due, finished = 'sent', t, t
            elif item['attempts'] >= p['notify_retry_attempts']:
                state, due, finished = 'dead', t, t
            else:
                delay = backoff_ms(item['attempts'], p['notify_retry_base_ms'], p['notify_retry_max_ms'])
                state, due, finished = 'pending', t+max(delay, retry_after), None
            result = await execute(c, """UPDATE notification_outbox SET state=:state,
                available_at=:due,finished=:finished,last_error=:error,lease=NULL,lease_until=NULL
                WHERE id=:id AND state='sending' AND lease=:lease""", state=state, due=due,
                finished=finished, error=failure, id=item['id'], lease=item['lease'])
            return result.rowcount == 1

    async def counts(self):
        async with self.store.engine.connect() as c:
            return {r['state']: r['n'] for r in await rows(c,
                'SELECT state,count(*) n FROM notification_outbox GROUP BY state')}

    async def prune(self, before):
        # Keep DLQ until explicit operator action, keep daily dedupe for retention window.
        async with self.store.engine.begin() as c:
            await execute(c, """DELETE FROM notification_outbox
                WHERE state IN ('sent','local','suppressed') AND finished<:before""", before=before)


class TelegramTransport:
    def __init__(self, bot, chat_id):
        self.bot, self.chat_id = bot, chat_id

    @classmethod
    def from_env(cls, env=None, bot_factory=None):
        env = os.environ if env is None else env
        token = env.get('TELEGRAM_ADMIN_BOT_TOKEN', '').strip()
        chat = env.get('TELEGRAM_ADMIN_CHAT_ID', '').strip()
        if not token or not chat:
            return None
        try:
            chat_id = int(chat)
            if not chat_id or abs(chat_id) >= 2**63:
                raise ValueError()
            if bot_factory is None:
                from aiogram import Bot
                bot_factory = Bot
            return cls(bot_factory(token), chat_id)
        except Exception:
            # Never log token, chat ID or exception text from Aiogram.
            log.warning('Admin Telegram configuration invalid; local journal only')
            return None

    async def send(self, item):
        # No parse mode, payload contains only aggregate QA alerts.
        await asyncio.wait_for(self.bot.send_message(
            chat_id=self.chat_id, text=f"[QA {item['severity']}] {item['code']}\n{item['message']}"),
            SEND_TIMEOUT)

    async def close(self):
        await self.bot.session.close()


class NotificationSink:
    """Always maintain the local journal; enqueue only enabled event types."""
    def __init__(self, outbox, local, transport):
        self.outbox, self.local, self.transport = outbox, local, transport
        # PostgreSQL may be the very component that is down. Keep a bounded
        # process-local bridge until it recovers; Redis journal remains fallback.
        self.deferred = OrderedDict()

    async def flush(self):
        for key,event in list(self.deferred.items()):
            try:
                await self.outbox.enqueue(event,key,True)
            except Exception:
                return
            self.deferred.pop(key,None)

    async def send(self, event, *, day=None):
        key = 'daily:' + day if day else uuid.uuid4().hex
        try:
            inserted = await self.outbox.enqueue(event, key, self.transport is not None)
        except Exception:
            # PostgreSQL itself may be down. Local warning still survives when
            # Redis is available; retry daily durable enqueue on following tick.
            await self.local.send(event, day=day)
            if self.transport is not None:
                self.deferred[key]=event
                if len(self.deferred)>100:
                    self.deferred.popitem(last=False)
                    log.warning('Notification recovery buffer full; oldest event remains local only')
            log.warning('Notification outbox unavailable: %s', event.code)
            return False if day and self.transport is not None else True
        self.deferred.pop(key,None)
        if inserted:
            await self.local.send(event, day=day)
        return True

    async def prune(self, before):
        await self.outbox.prune(before)


class NotificationDispatcher:
    def __init__(self, outbox, transport, redis=None, prefix='checker-fixtures'):
        self.outbox, self.transport, self.redis = outbox, transport, redis
        self.mode_key = prefix + ':notification_transport'

    async def step(self):
        if self.transport is None:
            return False
        item = await self.outbox.claim()
        if item is None:
            return False
        try:
            await self.transport.send(item)
        except Exception as exc:
            # Aiogram TelegramRetryAfter has retry_after seconds. Preserve
            # server-defined delay; never write arbitrary exception text.
            from aiogram.exceptions import TelegramRetryAfter
            delay = int(exc.retry_after * 1000) if isinstance(exc, TelegramRetryAfter) else 0
            error = 'rate_limited' if delay else ('timeout' if isinstance(exc, TimeoutError) else 'telegram_error')
            await self.outbox.complete(item, failure=error, retry_after=delay)
        else:
            await self.outbox.complete(item)
        return True

    async def run(self, stop):
        while not stop.is_set():
            if self.redis is not None:
                try:
                    await self.redis.set(self.mode_key, 'telegram' if self.transport else 'local_only', ex=90)
                except Exception:
                    pass
            try:
                worked = await self.step()
            except Exception:
                # DB unavailable; do not terminate monitor or leak credentials.
                log.warning('Notification dispatcher temporarily unavailable')
                worked = False
            try:
                await asyncio.wait_for(stop.wait(), 3 if worked else 2)
            except TimeoutError:
                pass
