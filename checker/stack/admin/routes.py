from fastapi import APIRouter,Request,Response,HTTPException,Query
from pydantic import BaseModel,Field,ConfigDict
from datetime import datetime,timezone
import csv,io,re
from ...core import InvalidRequest,InsufficientCredits,Conflict,Store
from ..db import execute,one,rows,now,settings_tx
from ..policies import validate_settings, ALERT_CODES
from .auth import COOKIE,TTL,audit,ip
from ..privacy import clean_reason

router=APIRouter(prefix='/admin/api',tags=['fixture-admin'])

def auth(request):
    a=getattr(request.app.state,'admin',None)
    if a is None: raise HTTPException(404,'private admin disabled')
    return a

def require_reason(value):
    value=value.strip()
    if len(value)<3: raise HTTPException(422,'reason required')
    return clean_reason(value)

class Strict(BaseModel): model_config=ConfigDict(extra='forbid',strict=True)
class Login(Strict):
    name:str=Field(pattern=r'^[a-z0-9_-]{1,32}$')
    password:str=Field(min_length=1,max_length=256)
    code:str=Field(pattern=r'^[0-9]{6}$')
class SettingsPatch(Strict):
    price:int|None=Field(default=None,ge=1,le=10000)
    paused:bool|None=None
    maintenance:bool|None=None
    max_batch:int|None=Field(default=None,ge=1,le=5)
    max_running:int|None=Field(default=None,ge=1,le=2)
    credit_min:int|None=Field(default=None,ge=1,le=100000)
    credit_max:int|None=Field(default=None,ge=1,le=100000)
    per_user_running:int|None=Field(default=None,ge=1,le=2)
    provider_timeout_ms:int|None=Field(default=None,ge=100,le=30000)
    task_timeout_ms:int|None=Field(default=None,ge=1000,le=120000)
    captcha_timeout_ms:int|None=Field(default=None,ge=100,le=60000)
    task_retry_attempts:int|None=Field(default=None,ge=1,le=5)
    task_retry_base_ms:int|None=Field(default=None,ge=100,le=30000)
    task_retry_max_ms:int|None=Field(default=None,ge=100,le=120000)
    notify_retry_attempts:int|None=Field(default=None,ge=1,le=10)
    notify_retry_base_ms:int|None=Field(default=None,ge=1000,le=60000)
    notify_retry_max_ms:int|None=Field(default=None,ge=1000,le=3600000)
    notification_types:dict[str,bool]|None=None
    reason:str=Field(min_length=3,max_length=240)
class Adjustment(Strict):
    units:int=Field(ge=-100,le=100)
    request_key:str=Field(pattern=r'^[0-9a-f]{32}$')
    reason:str=Field(min_length=3,max_length=240)

@router.post('/login')
async def login(data:Login,request:Request,response:Response):
    a=auth(request); token,s=await a.login(request,data.name,data.password,data.code)
    response.set_cookie(COOKIE,token,max_age=TTL,httponly=True,secure=a.cfg.secure,samesite='strict',path='/admin/api')
    return s
@router.get('/session')
async def session(request:Request): return await auth(request).session(request)
@router.post('/logout')
async def logout(request:Request,response:Response):
    a=auth(request); s=await a.session(request,write=True); await a.logout(request,s); response.delete_cookie(COOKIE,path='/admin/api',secure=a.cfg.secure,httponly=True,samesite='strict'); return {'ok':True}

@router.get('/dashboard')
async def dashboard(request:Request):
    a=auth(request); await a.session(request); store=a.store; t=now(); day=86400000
    async with store.engine.connect() as c:
        users=await one(c,"""WITH joined AS (SELECT a.id,min(l.created) created FROM accounts a LEFT JOIN ledger l ON l.account_id=a.id GROUP BY a.id)
          SELECT count(*) total,count(*) FILTER(WHERE created>=:d) AS "day",count(*) FILTER(WHERE created>=:w) AS "week",count(*) FILTER(WHERE created>=:m) AS "month",
          (SELECT count(DISTINCT account_id) FROM batches WHERE created>=:d) active FROM joined""",d=t-day,w=t-7*day,m=t-30*day)
        tasks=await one(c,"SELECT count(*) total,count(*) FILTER(WHERE result IN ('OK','RISK')) successful,count(*) FILTER(WHERE result='UNAVAILABLE') unsuccessful,avg(t.finished-b.created) FILTER(WHERE t.finished IS NOT NULL) mean_ms FROM tasks t JOIN batches b ON b.id=t.batch_id")
        finance=await one(c,"SELECT COALESCE(sum(available_delta) FILTER(WHERE kind='test_credit'),0) credits,COALESCE(-sum(held_delta) FILTER(WHERE kind='capture'),0) consumed,COALESCE(sum(available_delta) FILTER(WHERE kind='release'),0) released FROM ledger")
        trend=await rows(c,'''SELECT to_char(to_timestamp(b.created / 1000.0) AT TIME ZONE 'UTC','YYYY-MM-DD') AS "day",count(*) total,count(*) FILTER(WHERE t.result IN ('OK','RISK')) successful FROM tasks t JOIN batches b ON b.id=t.batch_id WHERE b.created>=:w GROUP BY "day" ORDER BY "day"''',w=t-7*day)
    streams=request.app.state.streams; await streams.setup(); redis=await a.redis.ping()
    return {'users':dict(users),'tasks':dict(tasks),'finance':dict(finance),'queue':await store.metrics(),'streams':await streams.metrics(),'trend':trend,'infra':{'postgres':'ok','redis':'ok' if redis else 'unknown','workers':'heartbeat'},'mode':'fixture-only'}

@router.get('/users')
async def users(request:Request,q:str=Query('',max_length=64),page:int=Query(0,ge=0,le=1000)):
    a=auth(request); await a.session(request)
    if q and not re.fullmatch(r'[a-zA-Z0-9-]+',q): raise HTTPException(422,'only fixture identity')
    async with a.store.engine.connect() as c:
        records=await rows(c,"SELECT id,available,held,blocked,batch_limit FROM accounts WHERE id LIKE :q ORDER BY id LIMIT 21 OFFSET :off",q=q+'%',off=20*page)
    return {'items':records[:20],'has_next':len(records)>20,'page':page}

@router.get('/users/{account}')
async def user_detail(account:str,request:Request,ledger_page:int=Query(0,ge=0,le=1000),history_page:int=Query(0,ge=0,le=1000)):
    a=auth(request); await a.session(request)
    try: Store._account(account)
    except InvalidRequest: raise HTTPException(404,'fixture account not found') from None
    async with a.store.engine.connect() as c:
        row=await one(c,'SELECT id,available,held,blocked,batch_limit FROM accounts WHERE id=:a',a=account)
        if row is None: raise HTTPException(404,'fixture account not found')
        ledger=await rows(c,'SELECT id,kind,available_delta,held_delta,reason,created FROM ledger WHERE account_id=:a ORDER BY id DESC LIMIT 51 OFFSET :off',a=account,off=ledger_page*50)
    for entry in ledger: entry['reason']=clean_reason(entry['reason'])
    return {'account':dict(row),'ledger':ledger[:50],'ledger_has_next':len(ledger)>50,'ledger_page':ledger_page,'history':await a.store.history(account,page=history_page)}

class AccountControls(Strict):
    blocked:bool
    batch_limit:int|None=Field(default=None,ge=1,le=5)
    reason:str=Field(min_length=3,max_length=240)

@router.patch('/users/{account}/controls')
async def account_controls(account:str,data:AccountControls,request:Request):
    a=auth(request); actor=await a.session(request,'admin',write=True); why=require_reason(data.reason)
    try: Store._account(account)
    except InvalidRequest: raise HTTPException(404,'fixture account not found') from None
    async with a.store.engine.begin() as c:
        prior=await one(c,'SELECT blocked,batch_limit FROM accounts WHERE id=:a FOR UPDATE',a=account)
        if prior is None: raise HTTPException(404,'fixture account not found')
        await execute(c,'UPDATE accounts SET blocked=:blocked,batch_limit=:lim WHERE id=:a',a=account,blocked=data.blocked,lim=data.batch_limit)
        await audit(c,actor['name'],actor['role'],'account.controls',f"{account}: {int(prior['blocked'])}->{int(data.blocked)}, limit {prior['batch_limit']}->{data.batch_limit}",why,ip(request))
    return {'blocked':data.blocked,'batch_limit':data.batch_limit}

@router.post('/users/{account}/adjust')
async def adjust(account:str,data:Adjustment,request:Request):
    a=auth(request); s=await a.session(request,'superadmin',write=True); why=require_reason(data.reason)
    if not data.units: raise HTTPException(422,'nonzero test adjustment required')
    try: Store._account(account)
    except InvalidRequest: raise HTTPException(404,'fixture account not found') from None
    try:
        async with a.store.engine.begin() as c:
            if not await one(c,'SELECT id FROM accounts WHERE id=:a FOR UPDATE',a=account): raise HTTPException(404,'fixture account not found')
            prior=await one(c,'SELECT id FROM ledger WHERE key=:key',key='admin-adjust:'+data.request_key)
            if data.units>0 and not prior:
                policy=await settings_tx(c)
                if not policy['credit_min']<=data.units<=policy['credit_max']:
                    raise HTTPException(422,'test credit outside configured limits')
            changed=await a.store._entry(c,account,'admin-adjust:'+data.request_key,'admin_adjust',data.units,0,why)
            await audit(c,s['name'],s['role'],'test_adjust',f'{account}:{data.units:+d}',why,ip(request),'ok' if changed else 'duplicate')
    except (Conflict,InsufficientCredits): raise HTTPException(409,'conflict or insufficient test credits') from None
    return {'changed':changed,'balance':await a.store.balance(account)}

@router.get('/settings')
async def settings(request:Request):
    a=auth(request); await a.session(request); return await request.app.state.controls.cached_settings(a.store)
@router.patch('/settings')
async def patch_settings(data:SettingsPatch,request:Request):
    a=auth(request); s=await a.session(request,'admin',write=True); why=require_reason(data.reason)
    changes=data.model_dump(exclude={'reason','notification_types'},exclude_none=True)
    if data.notification_types is not None:
        if not set(data.notification_types)<=set(ALERT_CODES): raise HTTPException(422,'unknown notification type')
        changes.update({'notify_'+key:int(value) for key,value in data.notification_types.items()})
    if not changes: raise HTTPException(422,'no settings changed')
    async with a.store.engine.begin() as c:
        await execute(c,'SELECT pg_advisory_xact_lock(8101)')
        await execute(c,'SELECT pg_advisory_xact_lock(8102)')
        previous={r['key']:r['value'] for r in await rows(c,'SELECT key,value FROM settings ORDER BY key FOR UPDATE')}
        combined={**previous,**{key:int(value) for key,value in changes.items()}}
        try: validate_settings(combined)
        except ValueError as exc: raise HTTPException(422,str(exc)) from None
        for key,value in changes.items():
            if previous[key]==int(value): continue
            await execute(c,'UPDATE settings SET value=:v WHERE key=:key',v=int(value),key=key)
            await audit(c,s['name'],s['role'],'settings.change',f"{key}:{previous[key]}->{int(value)}",why,ip(request))
    await request.app.state.controls.invalidate(); return await a.store.settings()

@router.get('/finance')
async def finance(request:Request,kind:str=Query('',max_length=24),page:int=Query(0,ge=0,le=1000)):
    a=auth(request); await a.session(request)
    if kind not in ('','test_credit','hold','capture','release','admin_adjust'): raise HTTPException(422,'invalid kind')
    async with a.store.engine.connect() as c:
        records=await rows(c,"SELECT id,account_id,kind,available_delta,held_delta,reason,created FROM ledger WHERE (:k='' OR kind=:k) ORDER BY id DESC LIMIT 51 OFFSET :off",k=kind,off=page*50)
    for entry in records: entry['reason']=clean_reason(entry['reason'])
    return {'items':records[:50],'has_next':len(records)>50,'audit':await a.store.audit(),'currency':'test credits only'}
@router.get('/finance/export')
async def export(request:Request):
    a=auth(request); s=await a.session(request,'admin')
    async with a.store.engine.begin() as c:
        records=await rows(c,'SELECT id,account_id,kind,available_delta,held_delta,reason,created FROM ledger ORDER BY id DESC LIMIT 5000')
        await audit(c,s['name'],s['role'],'finance.export','test ledger','CSV export',ip(request))
    buf=io.StringIO(); w=csv.writer(buf); cols=['id','account_id','kind','available_delta','held_delta','reason','created']; w.writerow(cols)
    def escape(x): return "'"+x if isinstance(x,str) and x.lstrip().startswith(('=','+','-','@','\t','\r','\n')) else x
    for r in records:
        r['reason']=clean_reason(r['reason']); w.writerow([escape(r[k]) for k in cols])
    return Response(buf.getvalue(),media_type='text/csv',headers={'Content-Disposition':'attachment; filename="fixture-ledger.csv"'})
@router.get('/provider')
async def provider(request:Request):
    a=auth(request); await a.session(request)
    import os
    mode=os.getenv('CHECKER_MODE','stub')
    return {'mode':mode if mode in ('stub','mock') else 'disabled','external':False,'fixture_catalogue':5,'configuration':'disabled'}
@router.get('/captcha')
async def captcha(request:Request):
    a=auth(request); await a.session(request); return {'status':'disabled','solved':None,'errors':None,'cost':None}
@router.get('/notifications')
async def notifications(request:Request):
    a=auth(request); await a.session(request)
    from ..telemetry import LocalSink
    from ..notifications import NotificationOutbox
    prefix=request.app.state.streams.prefix
    status=await a.redis.get(prefix+':notification_transport') or 'unknown'
    return {'status':status,'items':await LocalSink(a.redis,prefix).recent(),'outbox':await NotificationOutbox(a.store).counts()}
@router.get('/audit')
async def audit_log(request:Request,page:int=Query(0,ge=0,le=1000)):
    a=auth(request); await a.session(request,'admin')
    async with a.store.engine.connect() as c: r=await rows(c,'SELECT id,actor,role,action,target,reason,ip,outcome,created FROM admin_audit ORDER BY id DESC LIMIT 51 OFFSET :off',off=page*50)
    for entry in r: entry['reason']=clean_reason(entry['reason'])
    return {'items':r[:50],'has_next':len(r)>50}

class Reason(Strict): reason:str=Field(min_length=3,max_length=240)
@router.post('/provider/test')
async def provider_test(data:Reason,request:Request):
    import os
    from ...providers import MockProvider,StubProvider,CheckContext
    a=auth(request); s=await a.session(request,'admin',write=True); why=require_reason(data.reason)
    mode=os.getenv('CHECKER_MODE','stub')
    if mode not in ('stub','mock'): raise HTTPException(409,'only local fixture providers are supported')
    p=MockProvider() if mode=='mock' else StubProvider()
    import asyncio
    policy=await a.store.settings()
    try:
        async with asyncio.timeout(policy['provider_timeout_ms']/1000):
            r=await p.check('fixture-alpha',CheckContext(0)); healthy=await p.healthcheck()
    except TimeoutError: raise HTTPException(504,'fixture provider timeout') from None
    async with a.store.engine.begin() as c: await audit(c,s['name'],s['role'],'provider.fixture_test',mode,why,ip(request))
    return {'mode':mode,'status':r.status,'healthy':healthy,'duration_ms':r.duration_ms,'fixture_only':True}

@router.post('/settings/emergency-stop')
async def emergency_stop(data:Reason,request:Request):
    a=auth(request); s=await a.session(request,'superadmin',write=True); why=require_reason(data.reason)
    async with a.store.engine.begin() as c:
        count=await a.store.emergency_stop_tx(c)
        await audit(c,s['name'],s['role'],'emergency.stop',f'released:{count}',why,ip(request))
    await request.app.state.controls.invalidate()
    return {'released_tasks':count,'paused':True,'emergency':True}

@router.post('/settings/emergency-reset')
async def emergency_reset(data:Reason,request:Request):
    a=auth(request); s=await a.session(request,'superadmin',write=True); why=require_reason(data.reason)
    async with a.store.engine.begin() as c:
        await execute(c,'SELECT pg_advisory_xact_lock(8101)')
        await execute(c,'SELECT pg_advisory_xact_lock(8102)')
        await execute(c,"UPDATE settings SET value=CASE WHEN key='emergency' THEN 0 ELSE 1 END WHERE key IN ('paused','emergency')")
        await audit(c,s['name'],s['role'],'emergency.reset','remains paused',why,ip(request))
    await request.app.state.controls.invalidate()
    return {'paused':True,'emergency':False}

@router.get('/payments')
async def payment_invoices(request:Request,status:str=Query('',max_length=24),provider:str=Query('',max_length=16),
                           days:int=Query(30,ge=1,le=3650),page:int=Query(0,ge=0,le=1000)):
    from ..payments.reporting import list_invoices,summary
    from ..payments.base import PaymentError
    a=auth(request); await a.session(request)
    try:
        result=await list_invoices(a.store,status,provider,days,page)
        service=getattr(request.app.state,'payments',None)
        return {**result,'summary':await summary(a.store,days),'enabled':list(service.providers) if service else [],
                'config_error':bool(getattr(request.app.state,'payments_config_error',False))}
    except PaymentError: raise HTTPException(422,'invalid payment filter') from None

@router.get('/payments/export')
async def export_payments(request:Request,status:str=Query('',max_length=24),provider:str=Query('',max_length=16),
                          days:int=Query(30,ge=1,le=3650)):
    from ..payments.reporting import list_invoices
    from ..payments.base import PaymentError
    a=auth(request); s=await a.session(request,'admin')
    try: result=await list_invoices(a.store,status,provider,days,0,5000)
    except PaymentError: raise HTTPException(422,'invalid payment filter') from None
    async with a.store.engine.begin() as c:
        await audit(c,s['name'],s['role'],'payment.export','external receipts','CSV export',ip(request))
    cols=['order_id','provider','environment','invoice_id','currency','amount','status','provider_status','created','updated',
          'review','review_reason','refund_status','paid_amount','fee_amount','fee_currency','recorded_at']
    def escape(v): return "'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@','\t','\r','\n')) else v
    out=io.StringIO(); w=csv.writer(out); w.writerow(cols)
    for r in result['items']: w.writerow([escape(r.get(k)) for k in cols])
    return Response(out.getvalue(),media_type='text/csv',headers={'Content-Disposition':'attachment; filename="payment-receipts.csv"',
        'X-Export-Truncated':'1' if result['has_next'] else '0'})

@router.post('/payments/reconcile')
async def reconcile_payments(data:Reason,request:Request):
    a=auth(request); s=await a.session(request,'admin',write=True); why=require_reason(data.reason)
    service=getattr(request.app.state,'payments',None)
    if service is None: raise HTTPException(409,'external payments disabled')
    # Bounded due batch; no user-supplied URLs or account mutations.
    if not await a.limits.permit('user','external-reconcile',limit=2,seconds=60):
        raise HTTPException(429,'reconciliation rate limited')
    async with a.store.engine.begin() as c:
        await audit(c,s['name'],s['role'],'payment.reconcile','due external invoices',why,ip(request))
    return await service.reconcile(limit=2)
