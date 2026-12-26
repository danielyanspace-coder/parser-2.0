"""Private fixture telemetry, no external provider or payment/CAPTCHA connector."""
import asyncio,json,logging,os,time
from datetime import datetime,timezone
from dataclasses import asdict,dataclass
from .db import one,CAPACITY
from ..providers import MockProvider,StubProvider

log=logging.getLogger('fixture-monitor')

@dataclass(frozen=True,slots=True)
class Alert:
    code:str
    severity:str
    message:str

async def collect(store,redis,streams,mode=None):
    mode=os.getenv('CHECKER_MODE','stub') if mode is None else mode
    data={'mode':mode if mode in ('stub','mock') else 'disabled','postgres_up':0,'redis_up':0,'provider_up':0,'external_configured':False,'db':{},'stream':{},'audit':{},'settings':{},'finance':{},'daily':{}}
    async def pg():
        try:
            async with asyncio.timeout(3):
                async with store.engine.connect() as c: await one(c,'SELECT 1 n')
                data['postgres_up']=1
                data['db']=await store.metrics(); data['settings']=await store.settings(); data['audit']=await store.audit()
                async with store.engine.connect() as c:
                    row=await one(c,"SELECT COALESCE(sum(available_delta) FILTER(WHERE kind='test_credit'),0) credits,COALESCE(-sum(held_delta) FILTER(WHERE kind='capture'),0) captured,COALESCE(sum(available_delta) FILTER(WHERE kind='release'),0) released FROM ledger")
                    data['finance']={k:int(v) for k,v in row.items()}
                    cutoff=int(time.time()*1000)-86400000
                    daily=await one(c,"SELECT count(*) FILTER(WHERE finished>=:cutoff) completed,count(*) FILTER(WHERE finished>=:cutoff AND result='UNAVAILABLE') unavailable FROM tasks",cutoff=cutoff)
                    money=await one(c,"SELECT COALESCE(sum(available_delta) FILTER(WHERE kind='test_credit'),0) credits,COALESCE(-sum(held_delta) FILTER(WHERE kind='capture'),0) captured,COALESCE(sum(available_delta) FILTER(WHERE kind='release'),0) released FROM ledger WHERE created>=:cutoff",cutoff=cutoff)
                    data['daily']={**dict(daily),**{k:int(v) for k,v in money.items()}}
        except Exception: data['postgres_up']=0
    async def cache():
        try:
            async with asyncio.timeout(3):
                data['redis_up']=int(bool(await redis.ping())); await streams.setup(); data['stream']=await streams.metrics()
        except Exception: data['redis_up']=0
    async def provider():
        if data['mode'] in ('stub','mock'):
            p=MockProvider() if data['mode']=='mock' else StubProvider()
            try: data['provider_up']=int(bool(await asyncio.wait_for(p.healthcheck(),1)))
            except Exception: data['provider_up']=0
    await asyncio.gather(pg(),cache(),provider())
    try: data['host_load_ratio']=os.getloadavg()[0]/max(os.cpu_count() or 1,1)
    except (AttributeError,OSError): data['host_load_ratio']=None
    return data

def alerts(snapshot,expected_workers=2):
    d=snapshot.get('db',{}); stream=snapshot.get('stream',{}); audit=snapshot.get('audit',{}); mode=snapshot.get('mode'); out=[]
    def add(code,severity,message): out.append(Alert(code,severity,message))
    if not snapshot.get('postgres_up'): add('postgres_down','critical','PostgreSQL недоступен либо не завершил проверку в срок.')
    if not snapshot.get('redis_up'): add('redis_down','critical','Redis недоступен либо не завершил проверку в срок.')
    if mode=='mock' and not snapshot.get('provider_up'): add('fixture_provider_down','critical','Локальный mock-провайдер не прошёл healthcheck.')
    if d.get('queued',0)+d.get('running',0)>=CAPACITY: add('queue_capacity','warning','Ёмкость закрытой тестовой очереди достигнута.')
    n=d.get('recent_completed',0); errors=d.get('recent_unavailable',0)
    if (mode=='mock' and errors>=5 and errors*2>=n) or d.get('recent_retries',0)>=3: add('error_surge','warning','Рост отказов или повторов за минуту в тестовой очереди.')
    if audit.get('ledger_mismatches',0) or audit.get('hold_mismatches',0): add('ledger_mismatch','critical','Сверка тестового ledger обнаружила расхождение.')
    if d.get('recent_admitted',0)>=50 or d.get('max_account_minute',0)>=10: add('fixture_burst','warning','Аномальный всплеск подачи синтетических задач.')
    if snapshot.get('redis_up') and 'active_workers' in stream and stream['active_workers']<expected_workers: add('worker_missing','critical','Heartbeat части ожидаемых локальных воркеров отсутствует.')
    if snapshot.get('host_load_ratio') is not None and snapshot['host_load_ratio']>=2: add('host_load','warning','Высокая системная load average на логический CPU; не измерение квоты контейнера.')
    return out

def prometheus(snapshot):
    d=snapshot.get('db',{}); st=snapshot.get('stream',{}); audit=snapshot.get('audit',{}); lines=[]
    def emit(name,value):
        if value is not None: lines.extend((f'# TYPE {name} gauge',f'{name} {float(value):.12g}'))
    for key in ('postgres_up','redis_up','provider_up','host_load_ratio'): emit('checker_fixture_'+key,snapshot.get(key))
    emit('checker_fixture_external_services_configured',0); emit('checker_fixture_external_cost_available',0)
    for key in ('queued','running','done','unavailable','retries','dead_letters','recent_admitted','max_account_minute'): emit('checker_fixture_tasks_'+key,d.get(key))
    if 'recent_completed' in d: emit('checker_fixture_throughput_per_second',d['recent_completed']/60)
    if 'queued' in d: emit('checker_fixture_queue_size',d['queued']+d['running'])
    lines.append('# TYPE checker_fixture_latency_seconds gauge')
    for key,q in (('p50_ms','0.5'),('p95_ms','0.95'),('p99_ms','0.99')):
        if d.get(key) is not None: lines.append(f'checker_fixture_latency_seconds{{quantile="{q}"}} {d[key]/1000:.12g}')
    for key in ('stream','pending','dead','active_workers'): emit('checker_fixture_'+key,st.get(key))
    for k in ('ledger_mismatches','hold_mismatches'): emit('checker_fixture_'+k,audit.get(k))
    return '\n'.join(lines)+'\n'

class LocalSink:
    """Fixed local alert messages; no live Telegram channel or external transport."""
    def __init__(self,redis,prefix): self.redis=redis; self.key=prefix+':local_alerts'
    async def send(self,event,*,day=None):
        try:
            if day and not await self.redis.set(self.key+':daily:'+day,'1',nx=True,ex=172800): return
            async with self.redis.pipeline(transaction=True) as p:
                stamp=int(time.time()*1000)
                p.zadd(self.key,{json.dumps({**asdict(event),'created':stamp},ensure_ascii=False):stamp}); p.zremrangebyscore(self.key,'-inf',stamp-90*86400000); p.zremrangebyrank(self.key,0,-101); p.expire(self.key,90*86400); await p.execute()
        except Exception: log.warning('fixture alert: %s (%s)',event.code,event.severity)
    async def recent(self):
        await self.redis.zremrangebyscore(self.key,'-inf',int(time.time()*1000)-90*86400000)
        return [json.loads(v) for v in await self.redis.zrevrange(self.key,0,49)]

class Monitor:
    def __init__(self,store,redis,streams,sink,*,expected_workers=2,retention_days=90):
        self.store=store; self.redis=redis; self.streams=streams; self.sink=sink; self.expected_workers=expected_workers; self.retention_days=retention_days; self.last={}; self.last_cleanup=None; self.last_report=None
        if type(retention_days) is not int or not 1<=retention_days<=3650: raise ValueError('invalid retention period')
    async def send(self,event,monotonic=None):
        t=time.monotonic() if monotonic is None else monotonic
        if event.code in self.last and t-self.last[event.code]<300: return False
        result=await self.sink.send(event); self.last[event.code]=t; return result is not False
    async def tick(self,when=None):
        when=when or datetime.now(timezone.utc); today=when.date().isoformat()
        if hasattr(type(self.sink),'flush'): await self.sink.flush()
        s=await collect(self.store,self.redis,self.streams)
        for event in alerts(s,self.expected_workers): await self.send(event)
        if s['postgres_up'] and self.last_cleanup!=today:
            try:
                await self.store.expire_history(self.retention_days)
                # Runtime notification sink additionally removes old terminal rows.
                if hasattr(type(self.sink),'prune'): await self.sink.prune(int(time.time()*1000)-max(2,self.retention_days)*86400000)
                self.last_cleanup=today
            except Exception: await self.send(Alert('retention_error','warning','Локальная очистка TTL не завершилась.'))
        if when.hour>=9 and self.last_report!=today:
            d=s['db']; f=s['daily']; msg=f"Сводка QA за последние 24ч: завершено {f.get('completed','н/д')}, UNAVAILABLE {f.get('unavailable','н/д')}; очередь сейчас {d.get('queued','н/д')}; тестовые начисления {f.get('credits','н/д')}, списания {f.get('captured','н/д')}, освобождения {f.get('released','н/д')}. Внешние платежи и расходы CAPTCHA отсутствуют."
            if await self.sink.send(Alert('daily_qa_report','info',msg),day=today) is not False:
                self.last_report=today
        return s
    async def run(self,stop):
        while not stop.is_set():
            await self.tick()
            try: await asyncio.wait_for(stop.wait(),30)
            except TimeoutError: pass
