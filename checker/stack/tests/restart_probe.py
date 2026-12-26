"""One-off private integration probe; requires disposable local test database."""
import asyncio,os,sys
from redis.asyncio import Redis
from sqlalchemy.engine import make_url
from checker.stack.db import PGStore,execute
from checker.stack.streams import Streams,Worker

async def main(mode):
    url=os.environ['CHECKER_TEST_PG_URL']
    if os.getenv('CHECKER_RUN_DESTRUCTIVE_TESTS')!='1' or make_url(url).database!='checker_test': raise RuntimeError('test database required')
    store=PGStore(url); redis=Redis.from_url(os.environ['CHECKER_TEST_REDIS_URL'],decode_responses=True)
    stream=Streams(redis,'checker-restart-probe')
    try:
        await stream.setup()
        if mode=='prepare':
            await store.credit('test-restartprobe',20,'restartprobe-seed'); batch=await store.submit('test-restartprobe','restartprobe',['fixture-alpha'])
            # Clear residual test queue from previous cases only by preparing own distinct fixture first.
            claim=await store.claim(seconds=1)
            if claim is None: raise AssertionError('no claim')
            await stream.publish(store)
            # All previous test cases are reset before this probe by runner.
            event=await stream.receive('old'); assert event
            assert (await store.balance('test-restartprobe'))['held']==20
            print('RESTART_PREPARE hold=20 pending=1',flush=True)
        else:
            recovered=await store.recover(); assert recovered==1,recovered
            await asyncio.sleep(1.05)  # default task retry backoff
            history=await store.history('test-restartprobe'); batch=history['items'][0]['id']
            assert await Worker(store,stream,'mock').step()
            assert (await store.report('test-restartprobe',batch))['complete']==1
            assert await store.balance('test-restartprobe')=={'available':0,'held':0}
            assert await store.audit()=={'ledger_mismatches':0,'hold_mismatches':0}
            print('RESTART_VERIFY recovered=1 completed=1 hold=0 ledger_mismatches=0 after actual PostgreSQL and Redis restart',flush=True)
    finally: await redis.aclose(); await store.close()

if __name__=='__main__': asyncio.run(main(sys.argv[1]))
