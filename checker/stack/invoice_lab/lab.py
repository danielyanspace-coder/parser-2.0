"""State-machine QA confined to an explicitly disposable PostgreSQL database.
Not imported by the bot, worker or running API; cannot accept actual payments.
"""
import asyncio,hashlib,os,uuid
from ...core import Store,InvalidRequest,Conflict
from ..db import execute,one,rows,now
from .source import FixtureSource,AMOUNTS

class InvoiceLab:
    def __init__(self,store,source):
        if os.getenv('CHECKER_RUN_DESTRUCTIVE_TESTS')!='1' or store.engine.url.database!='checker_test': raise RuntimeError('invoice lab requires disposable checker_test database')
        if type(source) is not FixtureSource: raise TypeError('only the built-in offline MockTransport source is allowed')
        self.store=store; self.source=source
    async def create(self,account,key,units):
        Store._account(account); Store._key(key)
        if type(units) is not int or units not in AMOUNTS: raise InvalidRequest('only fixed simulation units')
        async with self.store.engine.begin() as c:
            await execute(c,'INSERT INTO accounts(id) VALUES (:a) ON CONFLICT DO NOTHING',a=account)
            await execute(c,'SELECT id FROM accounts WHERE id=:a FOR UPDATE',a=account)
            old=await one(c,'SELECT id,units FROM lab_invoices WHERE account_id=:a AND request_key=:k',a=account,k=key)
            if old:
                if old['units']!=units: raise Conflict('fixture invoice key reused')
                invoice=old['id']
            else:
                invoice='sim-'+uuid.uuid4().hex
                await execute(c,"INSERT INTO lab_invoices(id,account_id,request_key,units,state,created) VALUES (:id,:a,:k,:u,'waiting',:t)",id=invoice,a=account,k=key,u=units,t=now())
        # Fake source is local/in-memory; repeat create is idempotent in this source.
        return await self.source.create(invoice,units)
    async def invoice(self,account,invoice):
        Store._account(account)
        async with self.store.engine.connect() as c:
            row=await one(c,'SELECT id,units,received,state FROM lab_invoices WHERE id=:id AND account_id=:a',id=invoice,a=account)
            if row is None: raise InvalidRequest('fixture invoice not found')
            return dict(row)
    async def _notice(self,c,invoice,kind):
        await execute(c,'INSERT INTO lab_notices(invoice_id,kind,created) VALUES (:id,:kind,:t) ON CONFLICT DO NOTHING',id=invoice,kind=kind,t=now())
    async def event(self,body,signature):
        data=self.source.validate(body,signature); d=hashlib.sha256(body).hexdigest()
        async with self.store.engine.begin() as c:
            r=await one(c,'SELECT * FROM lab_invoices WHERE id=:id FOR UPDATE',id=data['invoice'])
            if not r: raise InvalidRequest('fixture invoice not found')
            old=await one(c,'SELECT invoice_id,digest,outcome FROM lab_events WHERE id=:id',id=data['event'])
            if old:
                if old['invoice_id']!=r['id'] or old['digest']!=d: raise Conflict('fixture event key changed')
                return {'outcome':old['outcome'],'duplicate':True}
            state=r['state']; received=r['received']; outcome='ignored'
            if state not in ('credited','expired','mismatch'):
                # State and amounts must match the mock fixture; never credit partial or overpayment.
                if data['state']=='expired': state='expired'; received=max(received,data['units']); outcome='expired'
                elif data['state']=='complete' and data['units']==r['units']:
                    await execute(c,'SELECT id FROM accounts WHERE id=:a FOR UPDATE',a=r['account_id'])
                    await self.store._entry(c,r['account_id'],'sim-invoice:'+r['id'],'test_credit',r['units'],0,'offline invoice simulation')
                    state='credited'; received=data['units']; outcome='credited'
                    await self._notice(c,r['id'],'credited')
                elif data['units']>r['units']:
                    state='mismatch'; received=data['units']; outcome='mismatch'; await self._notice(c,r['id'],'discrepancy')
                elif data['state'] in ('partial','complete'):
                    state='partial'; received=max(received,data['units']); outcome='partial'
                await execute(c,'UPDATE lab_invoices SET state=:s,received=:u WHERE id=:id',s=state,u=received,id=r['id'])
            await execute(c,'INSERT INTO lab_events(id,invoice_id,digest,outcome,created) VALUES (:id,:i,:d,:o,:t)',id=data['event'],i=r['id'],d=d,o=outcome,t=now())
            return {'outcome':outcome,'duplicate':False}
    async def poll(self,account,invoice):
        await self.invoice(account,invoice)
        result=await self.source.poll(invoice)
        if result is None: return None
        body,signature=self.source.event(invoice)
        return await self.event(body,signature)
    async def reconcile(self):
        # Reports only; never creates/changes balance entries on discrepancy.
        async with self.store.engine.connect() as c:
            invoices=await rows(c,"""SELECT i.*,l.available_delta AS ledger_units,l.account_id AS ledger_account,l.kind AS ledger_kind
              FROM lab_invoices i LEFT JOIN ledger l ON l.key='sim-invoice:'||i.id ORDER BY i.created""")
        mismatches=[]
        for r in invoices:
            src=await self.source.poll(r['id'])
            expected=bool(src and src['state']=='complete' and src['received']==r['units'])
            recorded=r['state']=='credited'; ledger_ok=r['ledger_units']==r['units'] and r['ledger_account']==r['account_id'] and r['ledger_kind']=='test_credit'
            unexpected_ledger=r['ledger_units'] is not None and not recorded
            source_state = None if src is None else ('credited' if expected else 'mismatch' if src['received']>r['units'] and src['state']!='expired' else 'partial' if src['state'] in ('partial','complete') else src['state'])
            inconsistent=src is not None and (src['units']!=r['units'] or source_state!=r['state'] or src['received']!=r['received'])
            if src is None or expected!=recorded or (recorded and not ledger_ok) or unexpected_ledger or inconsistent:
                mismatches.append(r['id'])
                async with self.store.engine.begin() as c: await self._notice(c,r['id'],'discrepancy')
        return mismatches
    async def drain_notices(self,sink):
        # Local test sink only, not Telegram or external messages. At-least-once if sink succeeds then commit fails.
        async with self.store.engine.begin() as c:
            notices=await rows(c,'SELECT invoice_id,kind FROM lab_notices WHERE NOT sent ORDER BY created FOR UPDATE SKIP LOCKED')
            for n in notices:
                await sink(n['invoice_id'],n['kind'])
                await execute(c,'UPDATE lab_notices SET sent=true WHERE invoice_id=:id AND kind=:k',id=n['invoice_id'],k=n['kind'])
            return len(notices)

    async def reconcile_loop(self,stop,sink,interval=1.0):
        """Finite test scheduler: caller owns stop signal and mock sink; no deployed job."""
        if not .01<=interval<=10: raise ValueError('invalid lab interval')
        while not stop.is_set():
            await self.reconcile(); await self.drain_notices(sink)
            try: await asyncio.wait_for(stop.wait(),interval)
            except TimeoutError: pass
