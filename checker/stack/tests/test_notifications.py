"""Private Telegram delivery tests; all Bot API methods mocked, no live token."""
import asyncio
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock, patch
from aiogram.exceptions import TelegramRetryAfter
from aiogram.methods import SendMessage
from redis.asyncio import Redis

from checker.stack.db import PGStore, execute, one, now
from checker.stack.notifications import NotificationDispatcher, NotificationOutbox, NotificationSink, TelegramTransport
from checker.stack.telemetry import Alert, LocalSink, Monitor
from checker.stack.streams import Streams
from checker.stack.tests.settings_fixture import reset_runtime_settings
from test_stack import URL, REDIS, ENABLED, migration

EVENT=Alert('postgres_down','critical','PostgreSQL unavailable')


class NotificationUnit(unittest.IsolatedAsyncioTestCase):
    async def test_missing_credentials_no_bot_or_network(self):
        factory=Mock()
        for env in ({}, {'TELEGRAM_ADMIN_BOT_TOKEN':'fake'}, {'TELEGRAM_ADMIN_CHAT_ID':'-1001'},
                    {'TELEGRAM_ADMIN_BOT_TOKEN':'fake','TELEGRAM_ADMIN_CHAT_ID':'not-numeric'}):
            self.assertIsNone(TelegramTransport.from_env(env, factory))
        factory.assert_not_called()
        box,local=AsyncMock(),AsyncMock()
        box.enqueue.return_value=True
        await NotificationSink(box,local,None).send(EVENT)
        self.assertFalse(box.enqueue.await_args.args[2])
        local.send.assert_awaited_once()

    async def test_transport_mock_success(self):
        bot=Mock(); bot.send_message=AsyncMock()
        factory=Mock(return_value=bot)
        transport=TelegramTransport.from_env({'TELEGRAM_ADMIN_BOT_TOKEN':'fake','TELEGRAM_ADMIN_CHAT_ID':'-1001'},factory)
        await transport.send({'code':EVENT.code,'severity':EVENT.severity,'message':EVENT.message})
        bot.send_message.assert_awaited_once_with(chat_id=-1001,text='[QA critical] postgres_down\nPostgreSQL unavailable')

    async def test_outbox_failure_falls_back_without_token_leak(self):
        local,box=AsyncMock(),AsyncMock()
        box.enqueue.side_effect=ConnectionError('private-token')
        with self.assertLogs('fixture-monitor',level='WARNING') as logs:
            await NotificationSink(box,local,None).send(EVENT)
        local.send.assert_awaited_once()
        self.assertNotIn('private-token',str(logs.output))

    async def test_postgres_outage_recovers_buffer_without_direct_send(self):
        local,box=AsyncMock(),AsyncMock()
        box.enqueue.side_effect=[ConnectionError('offline'),True]
        sink=NotificationSink(box,local,Mock())
        self.assertTrue(await sink.send(EVENT))
        self.assertEqual(len(sink.deferred),1)
        await sink.flush()
        self.assertEqual(len(sink.deferred),0)
        self.assertEqual(box.enqueue.await_args_list[0].args,box.enqueue.await_args_list[1].args)
        local.send.assert_awaited_once()


@unittest.skipUnless(ENABLED,'disposable PostgreSQL/Redis required')
class NotificationIntegration(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        migration('upgrade','head')

    async def asyncSetUp(self):
        self.store=PGStore(URL); self.redis=Redis.from_url(REDIS,decode_responses=True)
        self.streams=Streams(self.redis,'checker-notification-tests')
        self.box=NotificationOutbox(self.store); self.local=LocalSink(self.redis,self.streams.prefix)
        self.bot=Mock(); self.bot.send_message=AsyncMock()
        self.transport=TelegramTransport(self.bot,-1001)
        self.sink=NotificationSink(self.box,self.local,self.transport)
        self.dispatch=NotificationDispatcher(self.box,self.transport)
        async with self.store.engine.begin() as c:
            await reset_runtime_settings(c)
        keys=[key async for key in self.redis.scan_iter(match=self.streams.prefix+':*')]
        if keys: await self.redis.delete(*keys)
        self.addAsyncCleanup(self.redis.aclose); self.addAsyncCleanup(self.store.close)

    async def row(self):
        async with self.store.engine.connect() as c:
            return dict(await one(c,'SELECT * FROM notification_outbox ORDER BY id LIMIT 1'))

    async def ready(self):
        async with self.store.engine.begin() as c:
            await execute(c,"UPDATE notification_outbox SET available_at=0 WHERE state='pending'")

    async def setting(self,key,value):
        async with self.store.engine.begin() as c:
            await execute(c,'UPDATE settings SET value=:v WHERE key=:key',v=value,key=key)

    async def test_persistent_success_and_no_duplicate(self):
        await self.sink.send(EVENT)
        self.assertEqual((await self.row())['state'],'pending')
        self.assertTrue(await self.dispatch.step()); self.assertFalse(await self.dispatch.step())
        r=await self.row(); self.assertEqual((r['state'],r['attempts']),('sent',1))
        self.assertEqual((await self.local.recent())[0]['code'],EVENT.code)
        self.bot.send_message.assert_awaited_once()

    async def test_retry_exponential_then_success_and_429(self):
        await self.setting('notify_retry_base_ms',1000)
        self.bot.send_message.side_effect=[RuntimeError('token secret'),TelegramRetryAfter(method=SendMessage(chat_id=-1001,text='x'),message='wait',retry_after=7),None]
        await self.sink.send(EVENT)
        start=now(); self.assertTrue(await self.dispatch.step())
        r=await self.row(); self.assertEqual((r['state'],r['attempts'],r['last_error']),('pending',1,'telegram_error'))
        self.assertGreaterEqual(r['available_at'],start+1000)
        self.assertFalse(await self.dispatch.step())
        await self.ready(); start=now(); await self.dispatch.step()
        r=await self.row(); self.assertGreaterEqual(r['available_at'],start+7000); self.assertEqual(r['last_error'],'rate_limited')
        await self.ready(); await self.dispatch.step()
        self.assertEqual((await self.row())['attempts'],3); self.assertEqual((await self.row())['state'],'sent')

    async def test_dlq_after_n_attempts(self):
        await self.setting('notify_retry_attempts',2)
        self.bot.send_message.side_effect=RuntimeError('secret token')
        await self.sink.send(EVENT); await self.dispatch.step(); await self.ready(); await self.dispatch.step()
        r=await self.row(); self.assertEqual((r['state'],r['attempts'],r['last_error']),('dead',2,'telegram_error'))
        self.assertFalse(await self.dispatch.step()); self.assertEqual(self.bot.send_message.await_count,2)

    async def test_expired_lease_and_fencing(self):
        await self.sink.send(EVENT); first=await self.box.claim(t=now())
        self.assertIsNone(await self.box.claim(t=now()))
        second=await self.box.claim(t=first['lease_until']+1)
        self.assertEqual(second['attempts'],2); self.assertNotEqual(first['lease'],second['lease'])
        self.assertFalse(await self.box.complete(first))
        self.assertTrue(await self.box.complete(second))

    async def test_fallback_daily_dedupe_and_disabled_types(self):
        local=NotificationSink(self.box,self.local,None)
        await local.send(EVENT)
        self.assertEqual((await self.row())['state'],'local')
        self.assertFalse(await self.dispatch.step()); self.bot.send_message.assert_not_awaited()
        await self.setting('notify_postgres_down',0)
        await self.sink.send(EVENT); self.assertEqual(await self.box.counts(),{'local':1})
        snap={'postgres_up':0,'redis_up':1,'db':{},'daily':{},'stream':{}}
        when=datetime(2026,1,1,9,tzinfo=timezone.utc)
        with patch('checker.stack.telemetry.collect',AsyncMock(return_value=snap)):
            await Monitor(self.store,self.redis,self.streams,self.sink).tick(when)
            await Monitor(self.store,self.redis,self.streams,self.sink).tick(when)
        self.assertEqual(await self.box.counts(),{'local':1,'pending':1})
        await self.dispatch.step()
        self.assertIn('daily_qa_report',self.bot.send_message.await_args.kwargs['text'])
        self.assertEqual(self.bot.send_message.await_count,1)

    async def test_disable_queued_notification(self):
        await self.sink.send(EVENT); await self.setting('notify_postgres_down',0)
        self.assertFalse(await self.dispatch.step())
        self.assertEqual((await self.row())['state'],'suppressed')
        self.bot.send_message.assert_not_awaited()
