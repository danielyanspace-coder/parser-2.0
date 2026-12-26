import os,time,unittest,uuid
from unittest.mock import AsyncMock,Mock,patch
from cryptography.fernet import Fernet
from redis.asyncio import Redis
from checker.stack.db import PGStore,execute,one
from checker.stack.streams import Streams
from checker.stack.privacy import clean_reason,audit_peer
from checker.stack.admin.auth import audit
from checker.stack.telemetry import collect,alerts,prometheus,Monitor,LocalSink
from checker.core import InvalidRequest,Conflict
from checker.providers import Status
from test_stack import URL,REDIS,ENABLED,migration

class SafetyUnit(unittest.IsolatedAsyncioTestCase):
    async def test_alert_classification_and_dedup(self):
        snapshot={'postgres_up':0,'redis_up':1,'provider_up':0,'mode':'mock','host_load_ratio':3,'db':{'queued':100,'recent_completed':6,'recent_unavailable':5,'recent_admitted':50},'stream':{'active_workers':0},'audit':{'hold_mismatches':1}}
        events=alerts(snapshot)+[e for e in alerts({'postgres_up':1,'redis_up':0}) if e.code=='redis_down']
        expected={'postgres_down','redis_down','fixture_provider_down','queue_capacity','error_surge','ledger_mismatch','fixture_burst','worker_missing','host_load'}
        self.assertEqual({e.code for e in events},expected)
        sink=AsyncMock(); monitor=Monitor(None,None,None,sink)
        for event in events:
            self.assertTrue(await monitor.send(event,0)); self.assertFalse(await monitor.send(event,1))
        self.assertEqual(sink.send.await_count,len(expected))
        self.assertTrue(await monitor.send(events[0],301))
    async def test_local_log_fallback(self):
        from checker.stack.telemetry import Alert
        broken=Mock()
        broken.pipeline.side_effect=ConnectionError('private 123456789012')
        with self.assertLogs('fixture-monitor',level='WARNING') as logs:
            await LocalSink(broken,'unit').send(Alert('redis_down','critical','private 123456789012'))
        self.assertIn('redis_down',str(logs.output)); self.assertNotIn('123456789012',str(logs.output))
    async def test_privacy_helpers(self):
        self.assertNotIn('123456789012',clean_reason('test 123456789012'))
        with patch.dict(os.environ,{'CHECKER_AUDIT_FERNET_KEY':''}):
            self.assertEqual(audit_peer('192.0.2.123'),('•••• .123',None))
        with patch.dict(os.environ,{'CHECKER_AUDIT_FERNET_KEY':'bad'}):
            with self.assertRaises(ValueError): audit_peer('192.0.2.123')

@unittest.skipUnless(ENABLED,'disposable PostgreSQL/Redis not configured')
class SafetyIntegration(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls): migration('upgrade','head')
    async def asyncSetUp(self):
        self.store=PGStore(URL); self.redis=Redis.from_url(REDIS,decode_responses=True)
        self.streams=Streams(self.redis,'checker-safety-'+uuid.uuid4().hex)
        await self.streams.setup()
        async with self.store.engine.begin() as c:
            await execute(c,'TRUNCATE admin_audit,outbox,ledger,tasks,batches,accounts RESTART IDENTITY CASCADE')
            await execute(c,"UPDATE settings SET value=CASE key WHEN 'price' THEN 20 WHEN 'max_batch' THEN 5 WHEN 'max_running' THEN 2 ELSE 0 END")
        self.addAsyncCleanup(self.cleanup)
    async def cleanup(self):
        keys=[key async for key in self.redis.scan_iter(match=self.streams.prefix+':*')]
        if keys: await self.redis.delete(*keys)
        await self.redis.aclose(); await self.store.close()
    async def test_emergency_fences_claim_and_releases(self):
        await self.store.credit('test-a',100,'seed')
        b=await self.store.submit('test-a','b',['fixture-alpha','fixture-beta','fixture-delta'])
        claim=await self.store.claim()
        self.assertEqual(await self.store.emergency_stop(),3)
        self.assertFalse(await self.store.finish(claim,Status.OK))
        self.assertEqual(await self.store.balance('test-a'),{'available':100,'held':0})
        self.assertEqual((await self.store.report('test-a',b))['complete'],3)
        self.assertTrue(all(x['result']=='UNAVAILABLE' for x in (await self.store.report('test-a',b))['tasks']))
        await self.store.settings(paused=False)
        self.assertIsNone(await self.store.claim())
        with self.assertRaises(InvalidRequest): await self.store.submit('test-a','new',['fixture-alpha'])
        self.assertEqual(await self.store.emergency_stop(),0)
        self.assertEqual(await self.store.audit(),{'ledger_mismatches':0,'hold_mismatches':0})
    async def test_ttl_encryption_and_tombstone(self):
        await self.store.credit('test-a',100,'seed')
        b=await self.store.submit('test-a','old',['fixture-alpha']); await self.store.finish(await self.store.claim(),Status.OK)
        await self.store.submit('test-a','open',['fixture-beta'])
        old=int(time.time()*1000)-91*86400000
        key=Fernet.generate_key()
        with patch.dict(os.environ,{'CHECKER_AUDIT_FERNET_KEY':key.decode()}):
            async with self.store.engine.begin() as c:
                await audit(c,'admin','admin','test','fixture','reason 123456789012','192.0.2.123')
                r=await one(c,'SELECT ip,ip_ciphertext,reason FROM admin_audit')
                self.assertNotIn('123456789012',r['reason']); self.assertNotEqual(r['ip'],'192.0.2.123')
                self.assertEqual(Fernet(key).decrypt(r['ip_ciphertext'].encode()).decode(),'192.0.2.123')
                await execute(c,'UPDATE admin_audit SET created=:t',t=old)
                await execute(c,'UPDATE tasks SET finished=:t WHERE batch_id=:b',t=old,b=b)
                await execute(c,'UPDATE batches SET created=:t',t=old)
        self.assertEqual(await self.store.expire_history(),{'tasks':1,'audit':1})
        with self.assertRaises(InvalidRequest): await self.store.report('test-a',b)
        with self.assertRaises(Conflict): await self.store.submit('test-a','old',['fixture-alpha'])
        self.assertEqual(await self.store.balance('test-a'),{'available':60,'held':20})
        self.assertEqual(await self.store.audit(),{'ledger_mismatches':0,'hold_mismatches':0})
    async def test_metrics_and_local_sink(self):
        from checker.stack.api import app
        import httpx
        await self.store.credit('test-a',100,'seed')
        await self.store.submit('test-a','b',['fixture-alpha']); await self.store.finish(await self.store.claim(),Status.OK)
        await self.streams.heartbeat('test-worker')
        snapshot=await collect(self.store,self.redis,self.streams,mode='mock')
        self.assertEqual(snapshot['postgres_up'],1,snapshot)
        self.assertEqual(snapshot['redis_up'],1); self.assertEqual(snapshot['stream']['active_workers'],1)
        self.assertEqual(snapshot['db']['done'],1)
        self.assertEqual(snapshot['daily']['captured'],20)
        result=prometheus(snapshot); self.assertIn('checker_fixture_tasks_done 1',result)
        self.assertIn('checker_fixture_active_workers 1',result)
        app.state.store=self.store; app.state.redis=self.redis; app.state.streams=self.streams
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://testserver') as client:
            response=await client.get('/metrics'); self.assertEqual(response.status_code,200); self.assertIn('checker_fixture_tasks_done 1',response.text)
            self.assertEqual((await client.get('/metrics/json')).json()['stream']['active_workers'],1)
        sink=LocalSink(self.redis,self.streams.prefix)
        from checker.stack.telemetry import Alert
        await sink.send(Alert('fixture_test','info','synthetic event'))
        self.assertEqual((await sink.recent())[0]['code'],'fixture_test')
        from datetime import datetime,timezone
        mock=AsyncMock(); monitor=Monitor(self.store,self.redis,self.streams,mock,expected_workers=1)
        when=datetime(2026,1,1,9,tzinfo=timezone.utc)
        await monitor.tick(when); await monitor.tick(when)
        self.assertEqual(sum(call.args[0].code=='daily_qa_report' for call in mock.send.await_args_list),1)
        await self.streams.drop_heartbeat('test-worker')
        self.assertEqual((await self.streams.metrics())['active_workers'],0)
