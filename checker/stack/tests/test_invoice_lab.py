"""Mock HTTP and actual disposable PG; no real checkout or external webhook."""
import asyncio,os,secrets,unittest,json
from unittest.mock import AsyncMock
import httpx
from fastapi import FastAPI,Request,HTTPException
from checker.core import Conflict,InvalidRequest
from checker.stack.db import PGStore,execute,one
from checker.stack.invoice_lab.source import FixtureSource,LabKeyMissing,BadLabSignature
from checker.stack.invoice_lab.lab import InvoiceLab
from test_stack import URL,ENABLED,migration

class SourceTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_lab_key(self):
        with self.assertRaisesRegex(LabKeyMissing,'local ephemeral lab key'): FixtureSource(b'')
    async def test_mock_http_cannot_call_external(self):
        source=FixtureSource(secrets.token_bytes(32)); self.addAsyncCleanup(source.close)
        r=await source.client.get('https://external.invalid/')
        self.assertEqual(r.status_code,400)

@unittest.skipUnless(ENABLED,'disposable PostgreSQL/Redis test services not configured')
class InvoiceLabTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls): migration('upgrade','head')
    async def asyncSetUp(self):
        self.store=PGStore(URL); self.source=FixtureSource(secrets.token_bytes(32)); self.lab=InvoiceLab(self.store,self.source)
        self.addAsyncCleanup(self.store.close); self.addAsyncCleanup(self.source.close)
        async with self.store.engine.begin() as c:
            await execute(c,'TRUNCATE outbox,ledger,tasks,batches,accounts RESTART IDENTITY CASCADE')
        self.account='test-invoice'
        # ASGI app exists only inside this test; no public webhook in actual API.
        app=FastAPI()
        @app.post('/test-event')
        async def event(r:Request):
            try: return await self.lab.event(await r.body(),r.headers.get('x-fixture-signature',''))
            except BadLabSignature: raise HTTPException(401,'invalid fixture signature') from None
            except Conflict: raise HTTPException(409,'fixture conflict') from None
            except (InvalidRequest,ValueError): raise HTTPException(400,'invalid fixture event') from None
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://lab.test'); self.addAsyncCleanup(self.client.aclose)
    async def new(self,key='invoice',units=40):
        return (await self.lab.create(self.account,key,units))['fixture_id']
    async def send(self,body,sig): return await self.client.post('/test-event',content=body,headers={'x-fixture-signature':sig})
    async def test_create_idempotent_fixed_amount(self):
        i=await self.new(); self.assertEqual(i,await self.new()); self.assertTrue(i.startswith('sim-'))
        self.assertEqual((await self.lab.invoice(self.account,i))['state'],'waiting')
        self.assertEqual((await self.source.poll(i))['units'],40)
        with self.assertRaises(InvalidRequest): await self.new('other',21)
        with self.assertRaises(Conflict): await self.new('invoice',20)
        with self.assertRaises(InvalidRequest): await self.lab.invoice('test-other',i)
    async def test_ten_signed_events_one_credit_and_notice(self):
        i=await self.new(); body,sig=self.source.simulate(i,'complete',40)
        responses=await asyncio.gather(*(self.send(body,sig) for _ in range(10)))
        self.assertTrue(all(r.status_code==200 for r in responses)); self.assertEqual(sum(not r.json()['duplicate'] for r in responses),1)
        # Independent event id for same invoice must still not credit twice.
        b2,s2=self.source.event(i); extra=await self.send(b2,s2); self.assertEqual(extra.json()['outcome'],'ignored')
        self.assertEqual(await self.store.balance(self.account),{'available':40,'held':0}); self.assertEqual(await self.store.audit(),{'ledger_mismatches':0,'hold_mismatches':0})
        sink=AsyncMock(); self.assertEqual(await self.lab.drain_notices(sink),1); sink.assert_awaited_once_with(i,'credited'); self.assertEqual(await self.lab.drain_notices(sink),0)
        async with self.store.engine.connect() as c:
            count=await one(c,'SELECT count(*) n FROM lab_events WHERE invoice_id=:id',id=i); self.assertEqual(count['n'],2)
    async def test_invalid_signature_rejected(self):
        i=await self.new(); body,sig=self.source.simulate(i,'complete',40); bad='0'*64 if sig!='0'*64 else '1'*64
        r=await self.send(body,bad); self.assertEqual(r.status_code,401); self.assertEqual((await self.lab.invoice(self.account,i))['state'],'waiting'); self.assertEqual((await self.store.balance(self.account))['available'],0)
    async def test_expired_no_credit_even_late_complete(self):
        i=await self.new(); self.assertEqual((await self.send(*self.source.simulate(i,'expired',0))).json()['outcome'],'expired')
        self.assertEqual((await self.send(*self.source.simulate(i,'complete',40))).json()['outcome'],'ignored'); self.assertEqual((await self.store.balance(self.account))['available'],0)
        self.assertEqual(await self.lab.reconcile(),[i])
    async def test_partial_then_poll_complete(self):
        i=await self.new(); self.assertEqual((await self.send(*self.source.simulate(i,'partial',10))).json()['outcome'],'partial')
        self.assertEqual((await self.store.balance(self.account))['available'],0)
        self.source.simulate(i,'complete',40); self.assertEqual((await self.lab.poll(self.account,i))['outcome'],'credited')
        self.assertEqual((await self.store.balance(self.account))['available'],40); self.assertEqual(await self.lab.reconcile(),[])
    async def test_complete_wrong_amount_and_overage(self):
        i=await self.new(); r=await self.send(*self.source.simulate(i,'complete',20)); self.assertEqual(r.json()['outcome'],'partial')
        self.assertEqual((await self.store.balance(self.account))['available'],0)
        r=await self.send(*self.source.simulate(i,'complete',100)); self.assertEqual(r.json()['outcome'],'mismatch'); self.assertEqual((await self.store.balance(self.account))['available'],0)
    async def test_reconciliation_alert_once_no_auto_credit(self):
        i=await self.new(); self.source.simulate(i,'complete',40) # missed simulated event
        self.assertEqual(await self.lab.reconcile(),[i]); self.assertEqual(await self.lab.reconcile(),[i]); self.assertEqual((await self.store.balance(self.account))['available'],0)
        sink=AsyncMock(); stop=asyncio.Event(); stop.set()
        # Scheduler test: schedule one iteration, then stop from its local sink.
        stop.clear()
        async def alert(invoice,kind): await sink(invoice,kind); stop.set()
        await asyncio.wait_for(self.lab.reconcile_loop(stop,alert,.01),1)
        sink.assert_awaited_once_with(i,'discrepancy'); self.assertEqual(await self.lab.drain_notices(sink),0)
    async def test_changed_event_id_payload_rejected(self):
        i=await self.new(); body,sig=self.source.simulate(i,'partial',10); self.assertEqual((await self.send(body,sig)).status_code,200)
        changed=json.loads(body); changed['state']='complete'; changed['units']=40; changed=json.dumps(changed).encode()
        self.assertEqual((await self.send(changed,self.source.sign(changed))).status_code,409); self.assertEqual((await self.store.balance(self.account))['available'],0)
    async def test_reconcile_missing_ledger_entry(self):
        i=await self.new(); await self.send(*self.source.simulate(i,'complete',40))
        # Corrupt only disposable test state, simulate a reconciliation discrepancy.
        async with self.store.engine.begin() as c: await execute(c,'DELETE FROM ledger WHERE key=:key',key='sim-invoice:'+i)
        self.assertEqual(await self.lab.reconcile(),[i]); self.assertEqual((await self.store.audit())['ledger_mismatches'],1)
    async def test_lab_guard(self):
        tmp=PGStore(URL.replace('/checker_test','/fixture')); self.addAsyncCleanup(tmp.close)
        with self.assertRaisesRegex(RuntimeError,'disposable'): InvoiceLab(tmp,self.source)
