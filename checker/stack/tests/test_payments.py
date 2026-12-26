"""HTTP MockTransport + disposable PostgreSQL; never contacts live payment APIs."""
import asyncio
import base64
import hashlib
import hmac
import json
import unittest
import uuid
from datetime import datetime,timezone,timedelta
from decimal import Decimal
from unittest.mock import AsyncMock
import httpx
from checker.stack.payments import PaymentError,PaymentStatus,CryptoBotProvider,HeleketProvider
from checker.stack.payments.heleket import php_json,signature
from checker.stack.payments.service import PaymentService
from checker.stack.payments.config import build_service
from checker.stack.payments.reporting import summary,list_invoices,prometheus_counts
from checker.stack.db import PGStore,execute,one
from checker.stack.api import app
from test_stack import URL,ENABLED,migration

TOKEN='fake-cryptopay-token'
KEY='fake-heleket-payment-key'
MERCHANT='e3e553e0-bdc4-45b3-9993-f2605972ffb6'
CALLBACK='https://merchant.example/payments/heleket/webhook'


class ProviderMock:
    def __init__(self):
        self.crypto={}; self.heleket={}; self.requests=[]; self.fail_create=False

    def __call__(self,r):
        self.requests.append(r)
        path=r.url.path
        if r.url.host in ('pay.crypt.bot','testnet-pay.crypt.bot'):
            assert r.headers['Crypto-Pay-API-Token']==TOKEN
            if path.endswith('/getMe'): return httpx.Response(200,json={'ok':True,'result':{'app_id':1}})
            if path.endswith('/createInvoice'):
                if self.fail_create: return httpx.Response(503)
                data=json.loads(r.content); iid=str(len(self.crypto)+1)
                result={'invoice_id':int(iid),'status':'active','asset':data['asset'],'currency_type':'crypto',
                        'amount':data['amount'],'payload':data['payload'],'bot_invoice_url':'https://t.me/send?start=invoice',
                        'expiration_date':(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat()}
                self.crypto[iid]=result
                return httpx.Response(200,json={'ok':True,'result':result})
            if path.endswith('/getInvoices'):
                iid=r.url.params['invoice_ids']
                return httpx.Response(200,json={'ok':True,'result':{'items':[self.crypto[iid]] if iid in self.crypto else []}})
        else:
            assert r.url.host in ('api.heleket.hk','api.heleket.com')
            assert r.headers['merchant']==MERCHANT
            assert r.headers['sign']==hashlib.md5(base64.b64encode(r.content)+KEY.encode()).hexdigest()
            data=json.loads(r.content)
            if path.endswith('/services'): return httpx.Response(200,json={'state':0,'result':[]})
            if path.endswith('/info'):
                result=self.heleket.get(data.get('uuid')) or next((x for x in self.heleket.values() if x['order_id']==data.get('order_id')),None)
                return httpx.Response(200,json={'state':0,'result':result})
            if path.endswith('/payment'):
                if self.fail_create: return httpx.Response(503)
                iid=str(uuid.uuid4())
                result={'uuid':iid,'order_id':data['order_id'],'currency':data['currency'],'amount':data['amount'],
                        'payment_status':'check','is_final':False,'payer_currency':data['currency'],'payer_amount':data['amount'],
                        'payment_amount':None,'url':'https://pay.heleket.hk/pay/'+iid,'address':'mock-address',
                        'expired_at':int((datetime.now(timezone.utc)+timedelta(hours=1)).timestamp())}
                self.heleket[iid]=result
                return httpx.Response(200,json={'state':0,'result':result})
        raise AssertionError('unexpected mock HTTP request')

    def paid(self,provider,iid,amount=None):
        data=(self.crypto if provider=='cryptobot' else self.heleket)[iid]
        if provider=='cryptobot':
            data.update(status='paid',paid_amount=amount or data['amount'],paid_asset=data['asset'],fee_amount='0.25',fee_asset=data['asset'])
        else:
            data.update(payment_status='paid',is_final=True,payment_amount=amount or data['amount'],commission='0.15')

    def webhook(self,provider,iid,*,bad=False):
        if provider=='cryptobot':
            event={'update_type':'invoice_paid','payload':{**self.crypto[iid],'status':'paid'}}
            raw=json.dumps(event,separators=(',',':'),ensure_ascii=False).encode()
            sign=hmac.new(hashlib.sha256(TOKEN.encode()).digest(),raw,hashlib.sha256).hexdigest()
            return raw,{'crypto-pay-api-signature':'0'*64 if bad else sign}
        event={'type':'payment','uuid':iid,'order_id':self.heleket[iid]['order_id'],'status':'paid','url':'https://example.test/a','additional_data':'тест'}
        encoded=signature(php_json(event),KEY)
        event['sign']='0'*32 if bad else encoded
        return php_json(event),{}


class ProviderHTTPTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fake=ProviderMock()
        self.http=httpx.AsyncClient(transport=httpx.MockTransport(self.fake))
        self.addAsyncCleanup(self.http.aclose)
        self.crypto=CryptoBotProvider(TOKEN,client=self.http)
        self.heleket=HeleketProvider(MERCHANT,KEY,callback_url=CALLBACK,client=self.http)

    async def test_crypto_create_status_health_and_signature(self):
        x=await self.crypto.create_invoice(123,Decimal('10.125'),'USDT','crypto-test')
        self.assertEqual(x.invoice_id,'1');self.assertTrue(x.pay_url.startswith('https://t.me/'))
        body=json.loads(self.fake.requests[0].content)
        self.assertEqual(body['amount'],'10.125');self.assertEqual(body['payload'],'crypto-test')
        self.assertEqual(await self.crypto.get_invoice_status(x.invoice_id),PaymentStatus.PENDING)
        self.fake.paid('cryptobot',x.invoice_id)
        self.assertEqual(await self.crypto.get_invoice_status(x.invoice_id),PaymentStatus.PAID)
        raw,headers=self.fake.webhook('cryptobot',x.invoice_id)
        self.assertTrue(await self.crypto.verify_webhook(raw,headers))
        self.assertFalse(await self.crypto.verify_webhook(raw+b' ',headers))
        self.assertTrue(await self.crypto.healthcheck())

    async def test_heleket_create_signed_wire_body_and_status(self):
        x=await self.heleket.create_invoice(123,Decimal('12.34'),'USDT','heleket-test')
        self.assertEqual(x.address,'mock-address');self.assertIn(x.invoice_id,x.pay_url)
        r=self.fake.requests[0]
        self.assertIn(b'\\/',r.content)
        self.assertEqual(r.headers['sign'],hashlib.md5(base64.b64encode(r.content)+KEY.encode()).hexdigest())
        self.assertEqual(await self.heleket.get_invoice_status(x.invoice_id),PaymentStatus.PENDING)
        self.fake.paid('heleket',x.invoice_id)
        self.assertEqual(await self.heleket.get_invoice_status('heleket-test'),PaymentStatus.PAID)
        raw,headers=self.fake.webhook('heleket',x.invoice_id)
        self.assertTrue(await self.heleket.verify_webhook(raw,headers))
        bad,_=self.fake.webhook('heleket',x.invoice_id,bad=True)
        self.assertFalse(await self.heleket.verify_webhook(bad,headers))
        self.assertTrue(await self.heleket.healthcheck())

    async def test_fail_closed_missing_keys_and_invalid_amount(self):
        with self.assertRaisesRegex(PaymentError,'TOKEN_required'): CryptoBotProvider('',client=self.http)
        with self.assertRaisesRegex(PaymentError,'must_match'): CryptoBotProvider(TOKEN,webhook_secret='unrelated',client=self.http)
        with self.assertRaisesRegex(PaymentError,'API_KEY_required'): HeleketProvider(MERCHANT,'',callback_url=CALLBACK,client=self.http)
        with self.assertRaises(PaymentError): await self.crypto.create_invoice(1,Decimal('NaN'),'USDT','order')
        with self.assertRaises(PaymentError): await self.heleket.create_invoice(1,0.1,'USDT','order')
        self.assertEqual(len(self.fake.requests),0)
        self.assertIsNone(await build_service(None,{}))
        with self.assertRaisesRegex(PaymentError,'EXTERNAL_ENABLED'): await build_service(None,{'PAYMENT_PROVIDER':'both'})
        with self.assertRaisesRegex(PaymentError,'TOKEN_required'):
            await build_service(None,{'PAYMENT_PROVIDER':'cryptobot','PAYMENT_EXTERNAL_ENABLED':'1'})

    async def test_heleket_duplicate_json_keys_and_signed_tampering(self):
        raw=b'{"type":"payment","type":"wallet","sign":"00000000000000000000000000000000"}'
        self.assertFalse(await self.heleket.verify_webhook(raw,{}))
        x=await self.heleket.create_invoice(123,Decimal('10'),'USDT','tamper')
        raw,_=self.fake.webhook('heleket',x.invoice_id)
        self.assertFalse(await self.heleket.verify_webhook(raw.replace(b'paid',b'fail'),{}))


@unittest.skipUnless(ENABLED,'disposable PostgreSQL/Redis required')
class PaymentIntegration(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls): migration('upgrade','head')

    async def asyncSetUp(self):
        self.store=PGStore(URL);self.fake=ProviderMock();self.http=httpx.AsyncClient(transport=httpx.MockTransport(self.fake))
        self.crypto=CryptoBotProvider(TOKEN,client=self.http)
        self.heleket=HeleketProvider(MERCHANT,KEY,callback_url=CALLBACK,client=self.http)
        self.alert=AsyncMock()
        self.service=PaymentService(self.store,{'cryptobot':self.crypto,'heleket':self.heleket},b'x'*32,alert=self.alert)
        app.state.payments=self.service
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://testserver')
        self.addAsyncCleanup(self.cleanup)
        async with self.store.engine.begin() as c:
            await execute(c,'TRUNCATE payment_ledger,payment_invoices')
            await execute(c,'TRUNCATE outbox,ledger,tasks,batches,accounts RESTART IDENTITY CASCADE')

    async def cleanup(self):
        app.state.payments=None
        await self.client.aclose();await self.http.aclose();await self.store.close()

    async def create(self,p,order='order-1',amount='10.25'):
        return await self.service.create_invoice(p,123,Decimal(amount),'USDT',order)

    async def callback(self,p,iid,bad=False):
        raw,headers=self.fake.webhook(p,iid,bad=bad)
        return await self.client.post('/payments/'+p+'/webhook',content=raw,headers=headers)

    async def invoice(self,order='order-1'):
        async with self.store.engine.connect() as c:
            return dict(await one(c,'SELECT * FROM payment_invoices WHERE order_id=:o',o=order))

    async def ledger(self):
        async with self.store.engine.connect() as c:
            return dict(await one(c,"SELECT count(*) n,COALESCE(sum(amount),0) total FROM payment_ledger"))

    async def test_cryptobot_invalid_valid_parallel_replay(self):
        x=await self.create('cryptobot'); self.fake.paid('cryptobot',x.invoice_id)
        n=len(self.fake.requests)
        self.assertEqual((await self.callback('cryptobot',x.invoice_id,True)).status_code,400)
        self.assertEqual(len(self.fake.requests),n)
        rs=await asyncio.gather(*(self.callback('cryptobot',x.invoice_id) for _ in range(10)))
        self.assertTrue(all(r.status_code==200 for r in rs),[r.text for r in rs])
        self.assertEqual(await self.ledger(),{'n':1,'total':Decimal('10.25')})
        self.assertEqual((await self.invoice())['status'],'paid')
        async with self.store.engine.connect() as c:
            self.assertEqual((await one(c,'SELECT count(*) n FROM ledger'))['n'],0)

    async def test_heleket_invalid_valid_parallel_replay(self):
        x=await self.create('heleket'); self.fake.paid('heleket',x.invoice_id)
        n=len(self.fake.requests)
        self.assertEqual((await self.callback('heleket',x.invoice_id,True)).status_code,400)
        self.assertEqual(len(self.fake.requests),n)
        rs=await asyncio.gather(*(self.callback('heleket',x.invoice_id) for _ in range(10)))
        self.assertTrue(all(r.status_code==200 for r in rs),[r.text for r in rs])
        self.assertEqual(await self.ledger(),{'n':1,'total':Decimal('10.25')})
        self.assertTrue(any(r.url.path.endswith('/info') for r in self.fake.requests))
        self.assertEqual((await self.invoice())['status'],'paid')

    async def test_heleket_underpaid_and_authoritative_status(self):
        x=await self.create('heleket')
        self.fake.heleket[x.invoice_id].update(payment_status='wrong_amount_waiting',is_final=False,payment_amount='5')
        # Even a correctly signed event saying paid cannot override /info.
        self.assertEqual((await self.callback('heleket',x.invoice_id)).status_code,200)
        self.assertEqual((await self.invoice())['status'],'underpaid')
        self.assertEqual((await self.ledger())['n'],0)
        self.fake.paid('heleket',x.invoice_id)
        self.assertEqual((await self.callback('heleket',x.invoice_id)).status_code,200)
        self.assertEqual((await self.ledger())['n'],1)

    async def test_expired_both_and_poll_reconcile(self):
        x=await self.create('cryptobot','crypto-exp'); y=await self.create('heleket','heleket-exp')
        self.fake.crypto[x.invoice_id]['status']='expired'
        self.fake.heleket[y.invoice_id].update(payment_status='expired',is_final=True)
        result=await self.service.reconcile()
        self.assertEqual(result['checked'],2)
        self.assertEqual((await self.invoice('crypto-exp'))['status'],'expired')
        self.assertEqual((await self.invoice('heleket-exp'))['status'],'expired')
        self.assertEqual((await self.ledger())['n'],0)

    async def test_provider_confirmed_paid_mismatch_and_overpayment(self):
        x=await self.create('heleket','partial')
        self.fake.paid('heleket',x.invoice_id,'9')
        await self.callback('heleket',x.invoice_id)
        self.assertEqual((await self.invoice('partial'))['review_reason'],'unverified_paid_amount')
        self.assertEqual((await self.ledger())['n'],0)
        y=await self.create('heleket','over')
        self.fake.paid('heleket',y.invoice_id,'11')
        for _ in range(2): await self.callback('heleket',y.invoice_id)
        self.assertEqual((await self.invoice('over'))['review_reason'],'overpaid')
        self.assertEqual(await self.ledger(),{'n':1,'total':Decimal('10.25')})

    async def test_no_repeat_on_ambiguous_creation(self):
        self.fake.fail_create=True
        with self.assertRaisesRegex(PaymentError,'creation_requires_review'):await self.create('cryptobot')
        self.fake.fail_create=False
        with self.assertRaisesRegex(PaymentError,'creation_requires_review'):await self.create('cryptobot')
        self.assertEqual(len(self.fake.requests),1)
        self.assertEqual((await self.invoice())['status'],'creation_unknown')
        self.assertEqual((await self.ledger())['n'],0)

    async def test_poll_paid_receipt_reporting_and_refund_review(self):
        x=await self.create('heleket')
        self.fake.paid('heleket',x.invoice_id)
        self.assertEqual((await self.service.reconcile())['paid'],1)
        stats=await summary(self.store)
        self.assertEqual(Decimal(stats['receipts'][0]['gross_received']),Decimal('10.25'))
        self.assertEqual(Decimal(stats['fees'][0]['fee_total']),Decimal('.15'))
        self.assertEqual(len((await list_invoices(self.store,'paid'))['items']),1)
        self.assertIn('checker_external_payment_receipts',await prometheus_counts(self.store))
        self.fake.heleket[x.invoice_id].update(payment_status='refund_paid',is_final=True)
        await self.callback('heleket',x.invoice_id)
        self.assertEqual((await self.invoice())['refund_status'],'refund_paid')
        self.assertTrue((await self.invoice())['review'])
        self.assertEqual((await self.ledger())['n'],1)
        self.alert.assert_awaited()

    async def test_scope_and_order_conflict(self):
        x=await self.create('cryptobot')
        replay=await self.create('cryptobot')
        self.assertEqual(replay.invoice_id,x.invoice_id)
        with self.assertRaisesRegex(PaymentError,'order_conflict'):await self.create('cryptobot',amount='11')
        other=CryptoBotProvider('different-key',client=self.http)
        alternate=PaymentService(self.store,{'cryptobot':other},b'x'*32)
        count=len(self.fake.requests)
        self.assertEqual(await alternate.refresh('cryptobot',x.invoice_id,'order-1'),'unknown')
        self.assertEqual(len(self.fake.requests),count)

    async def test_disabled_and_unknown_webhook(self):
        x=await self.create('cryptobot'); self.fake.paid('cryptobot',x.invoice_id)
        raw,headers=self.fake.webhook('cryptobot',x.invoice_id)
        # A different valid provider-owned order is ignored, never creates a receipt.
        unknown=json.loads(raw);unknown['payload']['payload']='unregistered';raw=json.dumps(unknown).encode()
        headers={'crypto-pay-api-signature':hmac.new(hashlib.sha256(TOKEN.encode()).digest(),raw,hashlib.sha256).hexdigest()}
        n=len(self.fake.requests)
        self.assertEqual((await self.client.post('/payments/cryptobot/webhook',content=raw,headers=headers)).status_code,200)
        self.assertEqual(len(self.fake.requests),n)
        app.state.payments=None
        self.assertEqual((await self.callback('cryptobot',x.invoice_id)).status_code,404)
        self.assertEqual((await self.ledger())['n'],0)

    async def test_final_underpayment_keeps_zero_receipts(self):
        x=await self.create('heleket')
        self.fake.heleket[x.invoice_id].update(payment_status='wrong_amount',is_final=True,payment_amount='3')
        self.assertEqual((await self.callback('heleket',x.invoice_id)).status_code,200)
        row=await self.invoice()
        self.assertEqual(row['status'],'underpaid')
        self.assertEqual(row['review_reason'],'final_underpayment')
        self.assertEqual((await self.ledger())['n'],0)
        self.alert.assert_awaited()

    async def test_testnet_scope_marks_environment_and_exact_reporting(self):
        testnet=CryptoBotProvider(TOKEN,network='testnet',client=self.http)
        service=PaymentService(self.store,{'cryptobot':testnet},b'x'*32)
        x=await service.create_invoice('cryptobot',123,Decimal('10.123456789012345678'),'USDT','testnet-order')
        self.fake.paid('cryptobot',x.invoice_id)
        self.assertEqual(await service.refresh('cryptobot',x.invoice_id,'testnet-order'),'paid')
        s=await summary(self.store)
        self.assertEqual(s['receipts'][0]['environment'],'testnet')
        self.assertEqual(s['receipts'][0]['face_total'],'10.123456789012345678')
        self.assertEqual(await self.service.refresh('cryptobot',x.invoice_id,'testnet-order'),'unknown')
