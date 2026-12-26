"""Local, bounded fixture runner; intentionally has no network operations."""
import asyncio
from .core import Store
from .providers import CheckContext, MockProvider, StubProvider, Status

async def run_one(store: Store, provider, *, timeout=2):
    claim=await asyncio.to_thread(store.claim)
    if claim is None: return False
    try:
        async with asyncio.timeout(timeout):
            result=await provider.check(claim.fixture, CheckContext(claim.id))
            status=Status(result.status)
    except Exception:
        status=Status.UNAVAILABLE
    await asyncio.to_thread(store.finish,claim,status)
    return True

async def drain(store: Store, provider, *, concurrency=4):
    if not isinstance(provider,(StubProvider,MockProvider)) or type(provider) not in (StubProvider,MockProvider):
        raise ValueError('only built-in offline providers may run')
    if type(concurrency) is not int or not 1<=concurrency<=8:
        raise ValueError('local worker concurrency must be 1..8')
    await asyncio.to_thread(store.recover)
    async def loop():
        while await run_one(store,provider): pass
    async with asyncio.TaskGroup() as group:
        for _ in range(concurrency): group.create_task(loop())
