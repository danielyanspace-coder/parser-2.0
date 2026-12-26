"""Local SQLite/fixture benchmark; no network, no real users or payments."""
import asyncio
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from .core import Store
from .providers import MockProvider
from .worker import drain

async def benchmark():
    with TemporaryDirectory() as tmp:
        store=Store(Path(tmp)/'benchmark.db')
        n=100
        for i in range(n): store.credit(f'test-{i}',20,f'seed-{i}')
        start=perf_counter()
        async def submit(i):
            at=perf_counter()
            batch=await asyncio.to_thread(store.submit,f'test-{i}',f'batch-{i}',['fixture-alpha'])
            return i,batch,(perf_counter()-at)*1000
        submissions=await asyncio.gather(*(submit(i) for i in range(n)))
        accepted_at=perf_counter()
        await drain(store,MockProvider(),concurrency=8)
        done_at=perf_counter()
        # Submission latencies are individually measured; completion is wall-clock for the entire drain.
        values=sorted(x[2] for x in submissions)
        def nearest(p): return values[max(0, __import__('math').ceil(p*n)-1)]
        completed=sum(store.report(f'test-{i}',b)['complete'] for i,b,_ in submissions)
        assert completed==n and store.audit()=={'ledger_mismatches':0,'hold_mismatches':0}
        return {'synthetic_submissions':n,'local_workers':8,'completed':completed,
                'submit_ms':{'p50':round(median(values),3),'p95':round(nearest(.95),3),'p99':round(nearest(.99),3)},
                'submit_wall_ms':round((accepted_at-start)*1000,3),'drain_wall_ms':round((done_at-accepted_at)*1000,3),
                'total_wall_ms':round((done_at-start)*1000,3),'throughput_tasks_s':round(n/(done_at-start),3),
                'audit':store.audit()}

if __name__=='__main__': print(json.dumps(asyncio.run(benchmark()),indent=2))
