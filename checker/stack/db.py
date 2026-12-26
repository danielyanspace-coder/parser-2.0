"""Transactional PostgreSQL implementation, constrained to synthetic fixtures."""
import time,uuid
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from ..core import Store,InvalidRequest,InsufficientCredits,Conflict,Claim
from ..providers import FIXTURES,Status
from .policies import backoff_ms

# Small private QA lab; no open-ended admission or arbitrary payloads.
CAPACITY=100

def now(): return time.time_ns()//1_000_000
async def execute(conn,sql,**params): return await conn.execute(text(sql),params)
async def one(conn,sql,**params): return (await execute(conn,sql,**params)).mappings().one_or_none()
async def rows(conn,sql,**params): return [dict(r) for r in (await execute(conn,sql,**params)).mappings()]

async def settings_tx(c):
    return {r['key']:r['value'] for r in await rows(c,'SELECT key,value FROM settings')}

async def retry_task(c,row,s):
    due=now()+backoff_ms(row['attempts'],s['task_retry_base_ms'],s['task_retry_max_ms'])
    await execute(c,"UPDATE tasks SET state='queued',lease=NULL,expires=NULL,available_at=:due WHERE id=:id",id=row['id'],due=due)
    await execute(c,"INSERT INTO outbox(task_id,kind) VALUES (:id,'wake')",id=row['id'])

class PGStore:
    def __init__(self,url):
        if not url.startswith('postgresql+asyncpg://'): raise ValueError('asyncpg URL required')
        self.engine=create_async_engine(url,pool_size=10,max_overflow=5,pool_pre_ping=True,hide_parameters=True)
    async def close(self): await self.engine.dispose()
    async def credit(self,account,amount,key,*,welcome=False):
        Store._account(account); Store._key(key)
        if type(amount) is not int or not 1<=amount<=100000: raise InvalidRequest('invalid test credit amount')
        async with self.engine.begin() as c:
            await execute(c,'INSERT INTO accounts(id) VALUES (:a) ON CONFLICT DO NOTHING',a=account)
            await execute(c,'SELECT id FROM accounts WHERE id=:a FOR UPDATE',a=account)
            previous=await one(c,'SELECT id FROM ledger WHERE key=:k',k='credit:'+key)
            if not previous and not welcome:
                s=await settings_tx(c)
                if not s['credit_min']<=amount<=s['credit_max']: raise InvalidRequest('test credit outside configured limits')
            return await self._entry(c,account,'credit:'+key,'test_credit',amount,0,'synthetic test credit')
    async def _entry(self,c,a,key,kind,av,held,reason):
        # Unique insert is the idempotency fence, rolled back with the balance mutation.
        previous=await one(c,'SELECT account_id,kind,available_delta,held_delta,reason FROM ledger WHERE key=:key',key=key)
        if previous:
            if tuple(previous.values())!=(a,kind,av,held,reason): raise Conflict('idempotency mismatch')
            return False
        result=await execute(c,'INSERT INTO ledger(account_id,key,kind,available_delta,held_delta,reason,created) VALUES (:a,:key,:kind,:av,:h,:r,:t) ON CONFLICT DO NOTHING',a=a,key=key,kind=kind,av=av,h=held,r=reason,t=now())
        if result.rowcount!=1: raise Conflict('concurrent idempotency key conflict')
        result=await execute(c,'UPDATE accounts SET available=available+:av,held=held+:h WHERE id=:a AND available+:av>=0 AND held+:h>=0',a=a,av=av,h=held)
        if result.rowcount!=1: raise InsufficientCredits('insufficient test credits')
        return True
    async def balance(self,a):
        Store._account(a)
        async with self.engine.connect() as c:
            row=await one(c,'SELECT available,held FROM accounts WHERE id=:a',a=a)
            return dict(row) if row else {'available':0,'held':0}
    async def settings(self,*,price=None,paused=None):
        if price is not None and (type(price) is not int or not 1<=price<=10000): raise InvalidRequest('invalid price')
        if paused is not None and type(paused) is not bool: raise InvalidRequest('invalid pause')
        async with self.engine.begin() as c:
            if price is not None: await execute(c,"UPDATE settings SET value=:v WHERE key='price'",v=price)
            if paused is not None: await execute(c,"UPDATE settings SET value=:v WHERE key='paused'",v=int(paused))
            return {r['key']:r['value'] for r in await rows(c,'SELECT key,value FROM settings')}
    async def submit(self,a,key,fixtures):
        Store._account(a); Store._key(key)
        if not isinstance(fixtures,list) or not 1<=len(fixtures)<=5 or any(type(f) is not str or f not in FIXTURES for f in fixtures) or len(set(fixtures))!=len(fixtures): raise InvalidRequest('invalid synthetic fixture list')
        async with self.engine.begin() as c:
            # Admission cap across processes. Account lock serializes concurrent holds.
            await execute(c,'SELECT pg_advisory_xact_lock(8101)')
            account=await one(c,'SELECT id,blocked,batch_limit FROM accounts WHERE id=:a FOR UPDATE',a=a)
            if not account: raise InsufficientCredits('account absent')
            prior=await one(c,'SELECT id FROM batches WHERE account_id=:a AND request_key=:k',a=a,k=key)
            if prior:
                existing=await rows(c,'SELECT fixture FROM tasks WHERE batch_id=:b ORDER BY position',b=prior['id'])
                if [r['fixture'] for r in existing]!=fixtures: raise Conflict('idempotency mismatch')
                return prior['id']
            s={r['key']:r['value'] for r in await rows(c,'SELECT key,value FROM settings')}
            if account['blocked']: raise InvalidRequest('fixture account blocked')
            if s['paused'] or s.get('emergency') or s['maintenance']: raise InvalidRequest('queue paused or under maintenance')
            if len(fixtures)>min(s['max_batch'],account['batch_limit'] or 5): raise InvalidRequest('fixture batch limit exceeded')
            active=await one(c,"SELECT count(*) AS n FROM tasks WHERE state<>'done'")
            if active['n']+len(fixtures)>CAPACITY: raise InvalidRequest('test queue capacity reached')
            b=uuid.uuid4().hex; p=s['price']; await self._entry(c,a,'hold:'+b,'hold',-p*len(fixtures),p*len(fixtures),'batch reservation')
            await execute(c,'INSERT INTO batches VALUES (:b,:a,:k,:t)',b=b,a=a,k=key,t=now())
            for i,f in enumerate(fixtures):
                row=await one(c,"INSERT INTO tasks(batch_id,position,fixture,price,state) VALUES (:b,:i,:f,:p,'queued') RETURNING id",b=b,i=i,f=f,p=p)
                await execute(c,"INSERT INTO outbox(task_id,kind) VALUES (:id,'wake')",id=row['id'])
            return b
    async def claim(self,seconds=None):
        async with self.engine.begin() as c:
            await execute(c,'SELECT pg_advisory_xact_lock(8102)')
            if (await one(c,"SELECT COALESCE(max(value),0) AS value FROM settings WHERE key IN ('paused','emergency')"))['value']: return None
            s=await settings_tx(c)
            running=await one(c,"SELECT count(*) n FROM tasks WHERE state='running'")
            if running['n']>=s['max_running']: return None
            # Lowered retry ceiling also applies to previously queued retries.
            exhausted=await rows(c,"SELECT t.*,b.account_id FROM tasks t JOIN batches b ON b.id=t.batch_id WHERE t.state='queued' AND t.attempts>=:max FOR UPDATE OF t SKIP LOCKED",max=s['task_retry_attempts'])
            for item in exhausted: await self._settle(c,item,Status.UNAVAILABLE,dead=True)
            row=await one(c,"""SELECT t.id,t.fixture,b.account_id FROM tasks t JOIN batches b ON b.id=t.batch_id JOIN accounts a ON a.id=b.account_id
              WHERE t.state='queued' AND t.available_at<=:at AND (SELECT count(*) FROM tasks x JOIN batches y ON y.id=x.batch_id WHERE y.account_id=b.account_id AND x.state='running')<:cap
              ORDER BY a.last_dispatch,t.id LIMIT 1 FOR UPDATE OF t SKIP LOCKED""",at=now(),cap=s['per_user_running'])
            if not row: return None
            lease=uuid.uuid4().hex
            await execute(c,"UPDATE tasks SET state='running',lease=:l,expires=:e,attempts=attempts+1 WHERE id=:id",l=lease,e=now()+(int(seconds*1000) if seconds is not None else s['task_timeout_ms']),id=row['id'])
            await execute(c,"UPDATE accounts SET last_dispatch=nextval('fixture_dispatch_seq') WHERE id=:a",a=row['account_id'])
            return Claim(row['id'],row['fixture'],lease)
    async def _settle(self,c,row,status,dead=False):
        paid=status in (Status.OK,Status.RISK); p=row['price']
        await self._entry(c,row['account_id'],f"finish:{row['id']}",'capture' if paid else 'release',0 if paid else p,-p,'task settlement')
        await execute(c,"UPDATE tasks SET state='done',result=:s,lease=NULL,expires=NULL,finished=:t WHERE id=:id",s=str(status),t=now(),id=row['id'])
        if dead: await execute(c,"INSERT INTO outbox(task_id,kind) VALUES (:id,'dead')",id=row['id'])
    async def finish(self,claim,status=None,*,retry=False):
        if not retry: status=Status(status)
        async with self.engine.begin() as c:
            row=await one(c,"""SELECT t.*,b.account_id FROM tasks t JOIN batches b ON b.id=t.batch_id WHERE t.id=:id AND t.state='running' AND t.lease=:l AND t.expires>:t FOR UPDATE OF t""",id=claim.id,l=claim.lease,t=now())
            if not row: return False
            s=await settings_tx(c)
            if retry and row['attempts']<s['task_retry_attempts']:
                await retry_task(c,row,s)
            else: await self._settle(c,row,Status.UNAVAILABLE if retry else status,dead=retry)
            return True
    async def recover(self):
        async with self.engine.begin() as c:
            expired=await rows(c,"SELECT t.*,b.account_id FROM tasks t JOIN batches b ON b.id=t.batch_id WHERE t.state='running' AND t.expires<=:t FOR UPDATE OF t SKIP LOCKED",t=now())
            s=await settings_tx(c)
            for row in expired:
                if row['attempts']>=s['task_retry_attempts']: await self._settle(c,row,Status.UNAVAILABLE,dead=True)
                else: await retry_task(c,row,s)
            return len(expired)
    async def report(self,a,b):
        Store._account(a)
        async with self.engine.connect() as c:
            if not await one(c,'SELECT id FROM batches WHERE id=:b AND account_id=:a',b=b,a=a): raise InvalidRequest('batch not found')
            r=await rows(c,'SELECT position,fixture,price,state,result FROM tasks WHERE batch_id=:b ORDER BY position',b=b)
            if not r: raise InvalidRequest('fixture results expired')
            return {'tasks':r,'total':len(r),'complete':sum(x['state']=='done' for x in r),'spent':sum(x['price'] for x in r if x['result'] in ('OK','RISK'))}
    async def history(self,a,page=0,size=5):
        Store._account(a)
        if type(page) is not int or not 0<=page<=1000 or type(size) is not int or not 1<=size<=20: raise InvalidRequest('invalid page')
        async with self.engine.connect() as c:
            r=await rows(c,"""SELECT b.id,b.created,count(t.id) total,count(*) FILTER (WHERE t.state='done') complete,COALESCE(sum(t.price) FILTER (WHERE t.result IN ('OK','RISK')),0) spent FROM batches b JOIN tasks t ON t.batch_id=b.id WHERE b.account_id=:a GROUP BY b.id ORDER BY b.created DESC,b.id DESC LIMIT :n OFFSET :off""",a=a,n=size+1,off=page*size)
            return {'items':r[:size],'page':page,'has_next':len(r)>size}
    async def audit(self):
        async with self.engine.connect() as c:
            l=await one(c,'SELECT count(*) n FROM accounts a WHERE a.available<>COALESCE((SELECT sum(available_delta) FROM ledger l WHERE l.account_id=a.id),0) OR a.held<>COALESCE((SELECT sum(held_delta) FROM ledger l WHERE l.account_id=a.id),0)')
            h=await one(c,"SELECT count(*) n FROM accounts a WHERE a.held<>COALESCE((SELECT sum(t.price) FROM tasks t JOIN batches b ON b.id=t.batch_id WHERE b.account_id=a.id AND t.state<>'done'),0)")
            return {'ledger_mismatches':l['n'],'hold_mismatches':h['n']}
    async def metrics(self):
        async with self.engine.connect() as c:
            return dict(await one(c,"""SELECT count(*) FILTER(WHERE t.state='queued') queued,
                count(*) FILTER(WHERE t.state='running') running,count(*) FILTER(WHERE t.state='done') done,
                count(*) FILTER(WHERE t.result='UNAVAILABLE') unavailable,
                COALESCE(sum(GREATEST(t.attempts-1,0)),0) retries,
                (SELECT count(*) FROM outbox WHERE kind='dead') dead_letters,
                count(*) FILTER(WHERE t.finished>=:cutoff) recent_completed,
                count(*) FILTER(WHERE t.finished>=:cutoff AND t.result='UNAVAILABLE') recent_unavailable,
                COALESCE(sum(GREATEST(t.attempts-1,0)) FILTER(WHERE b.created>=:cutoff OR t.finished>=:cutoff),0) recent_retries,
                count(*) FILTER(WHERE b.created>=:cutoff) recent_admitted,
                (SELECT COALESCE(max(n),0) FROM (SELECT count(*) n FROM tasks x JOIN batches y ON y.id=x.batch_id WHERE y.created>=:cutoff GROUP BY y.account_id) burst) max_account_minute,
                percentile_cont(0.5) WITHIN GROUP (ORDER BY t.finished-b.created) FILTER (WHERE t.state='done') p50_ms,
                percentile_cont(0.95) WITHIN GROUP (ORDER BY t.finished-b.created) FILTER (WHERE t.state='done') p95_ms,
                percentile_cont(0.99) WITHIN GROUP (ORDER BY t.finished-b.created) FILTER (WHERE t.state='done') p99_ms
                FROM tasks t JOIN batches b ON b.id=t.batch_id""",cutoff=now()-60000))

    async def emergency_stop_tx(self,c):
        """Stop admission/claims and settle every still-open synthetic hold atomically."""
        await execute(c,'SELECT pg_advisory_xact_lock(8101)')
        await execute(c,'SELECT pg_advisory_xact_lock(8102)')
        await execute(c,"UPDATE settings SET value=1 WHERE key IN ('paused','emergency')")
        opened=await rows(c,"SELECT t.*,b.account_id FROM tasks t JOIN batches b ON b.id=t.batch_id WHERE t.state<>'done' ORDER BY t.id FOR UPDATE OF t")
        for row in opened: await self._settle(c,row,Status.UNAVAILABLE)
        return len(opened)
    async def emergency_stop(self):
        async with self.engine.begin() as c: return await self.emergency_stop_tx(c)
    async def expire_history(self,days=90):
        if type(days) is not int or not 1<=days<=3650: raise ValueError('invalid retention period')
        before=now()-days*86400000
        async with self.engine.begin() as c:
            # Keep batch keys as idempotency tombstones and all ledger entries/balances.
            # Delete only wholly settled batches whose final task is older than cutoff.
            condition="t.batch_id IN (SELECT batch_id FROM tasks GROUP BY batch_id HAVING bool_and(state='done') AND max(finished)<:before)"
            await execute(c,"DELETE FROM outbox o USING tasks t WHERE o.task_id=t.id AND "+condition,before=before)
            deleted=await execute(c,"DELETE FROM tasks t WHERE "+condition,before=before)
            audit=await execute(c,'DELETE FROM admin_audit WHERE created<:before',before=before)
            return {'tasks':deleted.rowcount,'audit':audit.rowcount}
