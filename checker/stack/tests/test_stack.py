"""Destructive tests, only opt-in disposable checker_test database."""
import asyncio,os,subprocess,sys,unittest,uuid,time
from unittest.mock import AsyncMock
from sqlalchemy.engine import make_url
from redis.asyncio import Redis
from checker.stack.db import PGStore,execute
from checker.stack.tests.settings_fixture import reset_runtime_settings
from checker.stack.streams import Streams,Worker
from checker.stack.settings import Controls
from checker.core import InsufficientCredits,InvalidRequest
from checker.providers import Status

URL=os.getenv('CHECKER_TEST_PG_URL','')
REDIS=os.getenv('CHECKER_TEST_REDIS_URL','')
ENABLED=bool(URL and REDIS and os.getenv('CHECKER_RUN_DESTRUCTIVE_TESTS')=='1' and make_url(URL).database=='checker_test')

def migration(*args):
    subprocess.run([sys.executable,'-m','alembic','-c','checker/stack/alembic.ini',*args],check=True,env={**os.environ,'CHECKER_PG_URL':URL})

@unittest.skipUnless(ENABLED,'disposable PostgreSQL/Redis test services not configured')
class StackTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        migration('upgrade','head'); migration('downgrade','base'); migration('upgrade','head'); migration('check')
    async def asyncSetUp(self):
        self.store=PGStore(URL); self.redis=Redis.from_url(REDIS,decode_responses=True)
        self.streams=Streams(self.redis,'checker-test-'+uuid.uuid4().hex); await self.streams.setup()
        self.controls=Controls(self.redis,self.streams.prefix)
        async with self.store.engine.begin() as c:
            await execute(c,'TRUNCATE outbox,ledger,tasks,batches,accounts RESTART IDENTITY CASCADE')
            await reset_runtime_settings(c)
        self.addAsyncCleanup(self.cleanup)
    async def cleanup(self):
        keys=[key async for key in self.redis.scan_iter(match=self.streams.prefix+':*')]
        if keys: await self.redis.delete(*keys)
        await self.redis.aclose(); await self.store.close()
    async def seed(self,a='test-a',amount=100): await self.store.credit(a,amount,'seed-'+a)
    async def test_migrations_and_ledger_success(self):
        await self.seed(); b=await self.store.submit('test-a','b',['fixture-alpha','fixture-beta','fixture-gamma','fixture-delta','fixture-epsilon'])
        w=Worker(self.store,self.streams,'mock')
        for _ in range(5): self.assertTrue(await w.step())
        r=await self.store.report('test-a',b); self.assertEqual(r['spent'],80); self.assertEqual(r['complete'],5)
        self.assertEqual(await self.store.balance('test-a'),{'available':20,'held':0}); self.assertEqual(await self.store.audit(),{'ledger_mismatches':0,'hold_mismatches':0})
        self.assertEqual((await self.streams.metrics())['pending'],0)
    async def test_concurrent_holds(self):
        await self.seed()
        results=await asyncio.gather(*(self.store.submit('test-a',f'b{i}',['fixture-alpha']) for i in range(10)),return_exceptions=True)
        self.assertEqual(sum(isinstance(x,str) for x in results),5); self.assertEqual(sum(isinstance(x,InsufficientCredits) for x in results),5)
    async def test_retry_dead_and_release(self):
        await self.seed(); b=await self.store.submit('test-a','b',['fixture-alpha']); w=Worker(self.store,self.streams,'mock')
        w.provider.check=AsyncMock(side_effect=RuntimeError('test fault'))
        for _ in range(3):
            self.assertTrue(await w.step())
            async with self.store.engine.begin() as c:
                await execute(c,"UPDATE tasks SET available_at=0 WHERE state='queued'")
        await self.streams.publish(self.store); self.assertEqual((await self.streams.metrics())['dead'],1)
        self.assertEqual((await self.store.report('test-a',b))['tasks'][0]['result'],'UNAVAILABLE'); self.assertEqual(await self.store.balance('test-a'),{'available':100,'held':0}); self.assertEqual(w.errors,3); self.assertGreater(w.open_until,time.monotonic())
    async def test_crash_reclaim_and_restart(self):
        await self.seed(); b=await self.store.submit('test-a','b',['fixture-alpha']); await self.streams.publish(self.store)
        event=await self.streams.receive('crashed'); self.assertIsNotNone(event)
        # Abrupt process exit after a committed claim, without finalization/ack.
        code='''import asyncio,os,sys\nfrom checker.stack.db import PGStore\nasync def main():\n s=PGStore(sys.argv[1]); assert await s.claim(seconds=1); os._exit(17)\nasyncio.run(main())'''
        proc=await asyncio.create_subprocess_exec(sys.executable,'-c',code,URL); self.assertEqual(await proc.wait(),17)
        self.assertEqual((await self.store.balance('test-a'))['held'],20)
        await asyncio.sleep(1.05); await self.store.close(); self.store=PGStore(URL)
        self.assertEqual(await self.store.recover(),1)
        async with self.store.engine.begin() as c:
            await execute(c,"UPDATE tasks SET available_at=0 WHERE state='queued'")
        # Reclaim abandoned Redis group event, then complete recovered PG work.
        reclaimed=await self.streams.receive('replacement',idle_ms=1); self.assertEqual(reclaimed,event); await self.streams.ack(reclaimed)
        self.assertTrue(await Worker(self.store,self.streams,'mock').step())
        self.assertEqual((await self.store.report('test-a',b))['complete'],1); self.assertEqual(await self.store.balance('test-a'),{'available':80,'held':0})
    async def test_outbox_duplicate_after_redis_publish_failure(self):
        await self.seed(); b=await self.store.submit('test-a','b',['fixture-alpha'])
        original=self.redis.xadd
        async def uncertain(*args,**kwargs):
            await original(*args,**kwargs)
            raise ConnectionError('simulated lost Redis response')
        self.redis.xadd=uncertain
        try:
            with self.assertRaises(ConnectionError): await self.streams.publish(self.store)
        finally: self.redis.xadd=original
        self.assertEqual(await self.streams.publish(self.store),1)
        self.assertEqual((await self.streams.metrics())['stream'],2)
        w=Worker(self.store,self.streams,'mock'); self.assertTrue(await w.step()); self.assertFalse(await w.step())
        self.assertEqual((await self.store.report('test-a',b))['spent'],20); self.assertEqual(await self.store.audit(),{'ledger_mismatches':0,'hold_mismatches':0})
    async def test_pg_bot_service_contract(self):
        from checker.stack.service import PGTestService
        from checker.telegram.config import Config
        cfg=Config('fake',frozenset({101}),b'x'*32,mode='mock')
        service=PGTestService(self.store,cfg,self.streams,self.controls)
        self.assertEqual(await service.open_account(101),{'available':100,'held':0})
        b=await service.submit(101,1,'fixture-alpha'); self.assertEqual(b,await service.submit(101,1,'fixture-alpha'))
        await Worker(self.store,self.streams,'mock').step(); self.assertEqual((await service.report(101,b))['spent'],20)
        self.assertEqual((await service.balance(101))['available'],80); self.assertEqual(len((await service.history(101))['items']),1)
    async def test_round_robin_cap(self):
        await self.seed(); await self.seed('test-b'); await self.store.submit('test-a','a',['fixture-alpha','fixture-beta']); await self.store.submit('test-b','b',['fixture-delta','fixture-epsilon'])
        a=await self.store.claim(); b=await self.store.claim(); self.assertEqual(a.fixture,'fixture-alpha'); self.assertEqual(b.fixture,'fixture-delta'); self.assertIsNone(await self.store.claim())
        await self.store.finish(a,Status.OK); await self.store.finish(b,Status.OK)
        self.assertEqual((await self.store.claim()).fixture,'fixture-beta')
    async def test_graceful_stop(self):
        await self.seed(); b=await self.store.submit('test-a','b',['fixture-alpha']); w=Worker(self.store,self.streams,'mock'); stop=asyncio.Event(); entered=asyncio.Event(); release=asyncio.Event(); original=w.provider.check
        async def slow(*args): entered.set(); await release.wait(); return await original(*args)
        w.provider.check=slow; task=asyncio.create_task(w.run(stop)); await asyncio.wait_for(entered.wait(),3); stop.set(); release.set(); await asyncio.wait_for(task,3)
        self.assertEqual((await self.store.report('test-a',b))['complete'],1)
    async def test_rate_settings_cache(self):
        self.assertTrue(await self.controls.permit('user','test-a',limit=1)); self.assertFalse(await self.controls.permit('user','test-a',limit=1)); self.assertTrue(await self.controls.permit('ip','127.0.0.1',limit=1)); self.assertFalse(await self.controls.permit('ip','127.0.0.1',limit=1))
        self.assertEqual((await self.controls.cached_settings(self.store))['price'],20); await self.controls.change(self.store,price=30); self.assertEqual((await self.controls.cached_settings(self.store))['price'],30)
    async def test_100_synthetic_jobs(self):
        await asyncio.gather(*(self.seed(f'test-{i}',20) for i in range(100)))
        start=time.perf_counter()
        async def submit(i): return i,await self.store.submit(f'test-{i}','b',['fixture-alpha']),time.perf_counter()
        jobs=await asyncio.gather(*(submit(i) for i in range(100)))
        with self.assertRaises(InvalidRequest):
            await self.seed('test-extra'); await self.store.submit('test-extra','extra',['fixture-alpha'])
        stop=asyncio.Event(); workers=[asyncio.create_task(Worker(self.store,self.streams,'mock').run(stop)) for _ in range(2)]
        try:
            async with asyncio.timeout(60):
                while (await self.store.metrics())['done']<100: await asyncio.sleep(.02)
        finally:
            stop.set(); await asyncio.gather(*workers)
        elapsed=time.perf_counter()-start
        # Task finished and batch accepted timestamps measured in database milliseconds.
        async with self.store.engine.connect() as c:
            results=(await execute(c,'SELECT t.finished-b.created AS latency FROM tasks t JOIN batches b ON b.id=t.batch_id ORDER BY latency')).scalars().all()
        def percentile(p): return results[__import__('math').ceil(len(results)*p)-1]
        print(f'BENCHMARK completed=100 workers=2 elapsed_s={elapsed:.3f} tasks_s={100/elapsed:.3f} p50_ms={percentile(.5)} p95_ms={percentile(.95)} p99_ms={percentile(.99)}',flush=True)
        self.assertEqual(len(results),100); self.assertEqual(await self.store.audit(),{'ledger_mismatches':0,'hold_mismatches':0})
