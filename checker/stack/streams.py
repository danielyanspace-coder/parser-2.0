"""Durable wake notifications for the authoritative PostgreSQL fixture queue."""
import asyncio,time,uuid
from redis.exceptions import ResponseError
from .db import execute,rows
from ..providers import MockProvider,StubProvider,CheckContext

class Streams:
    def __init__(self,redis,prefix='checker-fixtures'):
        self.redis=redis; self.stream=prefix+':wake'; self.dead=prefix+':dead'; self.group=prefix+':workers'; self.prefix=prefix
    async def setup(self):
        try: await self.redis.xgroup_create(self.stream,self.group,id='0',mkstream=True)
        except ResponseError as e:
            if 'BUSYGROUP' not in str(e): raise
    async def publish(self,store):
        # Redis delivery is at-least-once. PG transaction retains unsent events on failure.
        async with store.engine.begin() as c:
            events=await rows(c,'SELECT id,task_id,kind FROM outbox WHERE NOT sent ORDER BY id LIMIT 100 FOR UPDATE SKIP LOCKED')
            for e in events:
                dest=self.dead if e['kind']=='dead' else self.stream
                opts={'maxlen':1000,'approximate':True} if dest==self.dead else {}
                await self.redis.xadd(dest,{'task':str(e['task_id']),'event':str(e['id'])},**opts)
                await execute(c,'UPDATE outbox SET sent=true WHERE id=:id',id=e['id'])
            return len(events)
    async def receive(self,consumer,*,idle_ms=5000,block=100):
        result=await self.redis.xautoclaim(self.stream,self.group,consumer,idle_ms,'0-0',count=1)
        if result[1]: return result[1][0][0]
        entries=await self.redis.xreadgroup(self.group,consumer,{self.stream:'>'},count=1,block=block)
        return entries[0][1][0][0] if entries else None
    async def ack(self,event):
        if event is not None:
            await self.redis.xack(self.stream,self.group,event)
            await self.redis.xdel(self.stream,event)
    async def heartbeat(self,consumer): await self.redis.set(self.prefix+':heartbeat:'+consumer,'1',ex=15)
    async def drop_heartbeat(self,consumer): await self.redis.delete(self.prefix+':heartbeat:'+consumer)
    async def metrics(self):
        pending=await self.redis.xpending(self.stream,self.group)
        active=len({key async for key in self.redis.scan_iter(match=self.prefix+':heartbeat:*')})
        return {'stream':await self.redis.xlen(self.stream),'pending':pending['pending'],'dead':await self.redis.xlen(self.dead),'active_workers':active}

class Worker:
    def __init__(self,store,streams,mode='stub'):
        if mode not in ('stub','mock'): raise ValueError('only built-in synthetic providers')
        self.store=store; self.streams=streams; self.provider=MockProvider() if mode=='mock' else StubProvider()
        self.consumer=uuid.uuid4().hex; self.failures=0; self.open_until=0.; self.errors=0
    async def step(self):
        await self.store.recover(); await self.streams.publish(self.store)
        if time.monotonic()<self.open_until: return False
        event=await self.streams.receive(self.consumer)
        # Wake event is a hint, not an assignment: fair selection and leases live in PG.
        # Poll on idle as well to recover a missing/lost Redis wakeup.
        claim=await self.store.claim()
        if claim is None:
            await self.streams.ack(event); return False
        try:
            policy=await self.store.settings()
            async with asyncio.timeout(policy['provider_timeout_ms']/1000): result=await self.provider.check(claim.fixture,CheckContext(claim.id))
        except Exception:
            self.errors+=1; self.failures+=1
            await self.store.finish(claim,retry=True)
            if self.failures>=3: self.open_until=time.monotonic()+1; self.failures=0
        else:
            self.failures=0; await self.store.finish(claim,result.status)
        await self.streams.ack(event); return True
    async def run(self,stop):
        try:
            while not stop.is_set():
                await self.streams.heartbeat(self.consumer)
                worked=await self.step()
                if not worked:
                    try: await asyncio.wait_for(stop.wait(),.05)
                    except TimeoutError: pass
        finally:
            try: await self.streams.drop_heartbeat(self.consumer)
            except Exception: pass  # TTL expires even if Redis is temporarily unreachable.
