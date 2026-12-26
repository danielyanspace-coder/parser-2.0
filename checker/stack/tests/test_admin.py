import asyncio,base64,os,secrets,time,unittest,uuid
from unittest.mock import patch
import httpx
from redis.asyncio import Redis
from checker.stack.api import app
from checker.stack.db import PGStore,execute
from checker.stack.tests.settings_fixture import reset_runtime_settings
from checker.stack.settings import Controls
from checker.stack.streams import Streams
from checker.stack.admin.auth import Auth,AdminConfig,User,password_hash,verify_password,totp_code
from test_stack import URL,REDIS,ENABLED,migration

class AuthUnit(unittest.TestCase):
    def test_rfc_totp_vector(self): self.assertEqual(totp_code('GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ',1,8),'94287082')
    def test_password_hash(self):
        x=password_hash('private synthetic key'); self.assertTrue(verify_password(x,'private synthetic key')); self.assertFalse(verify_password(x,'incorrect'))
    def test_admin_disabled_by_default(self):
        with patch.dict(os.environ,{'CHECKER_ADMIN_USERS_JSON':''}): self.assertIsNone(AdminConfig.from_env())

@unittest.skipUnless(ENABLED,'disposable PostgreSQL/Redis test services not configured')
class AdminTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        migration('upgrade','head'); cls.ph=password_hash('private-fixture-test-password')
    async def asyncSetUp(self):
        self.store=PGStore(URL); self.redis=Redis.from_url(REDIS,decode_responses=True)
        self.streams=Streams(self.redis,'checker-admin-tests-'+uuid.uuid4().hex); await self.streams.setup()
        self.controls=Controls(self.redis,self.streams.prefix)
        self.users={role:User(role,role,self.ph,base64.b32encode(secrets.token_bytes(20)).decode()) for role in ('viewer','admin','superadmin')}
        async with self.store.engine.begin() as c:
            await execute(c,'TRUNCATE admin_audit,outbox,ledger,tasks,batches,accounts RESTART IDENTITY CASCADE'); await reset_runtime_settings(c)
        app.state.store=self.store; app.state.redis=self.redis; app.state.streams=self.streams; app.state.controls=self.controls; app.state.admin=Auth(self.store,self.redis,AdminConfig(self.users,'http://testserver',False))
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://testserver')
        self.addAsyncCleanup(self.cleanup)
    async def cleanup(self):
        for p in (self.streams.prefix+':*','fixture-admin:*','fixture-admin-auth:*'):
            keys=[key async for key in self.redis.scan_iter(match=p)]
            if keys: await self.redis.delete(*keys)
        await self.client.aclose(); await self.redis.aclose(); await self.store.close()
    def code(self,role): return totp_code(self.users[role].totp_secret,int(time.time())//30)
    async def login(self,role):
        r=await self.client.post('/admin/api/login',json={'name':role,'password':'private-fixture-test-password','code':self.code(role)}); self.assertEqual(r.status_code,200,r.text); return r.json()
    async def test_login_2fa_and_replay_logout(self):
        r=await self.client.get('/admin/api/dashboard'); self.assertEqual(r.status_code,401)
        a=await self.login('viewer'); self.assertEqual(a['role'],'viewer'); self.assertEqual((await self.client.get('/admin/api/session')).status_code,200)
        repeated=await self.client.post('/admin/api/login',json={'name':'viewer','password':'private-fixture-test-password','code':self.code('viewer')}); self.assertEqual(repeated.status_code,401)
        r=await self.client.post('/admin/api/logout',headers={'x-csrf-token':a['csrf']}); self.assertEqual(r.status_code,200); self.assertEqual((await self.client.get('/admin/api/session')).status_code,401)
    async def test_login_rate_limit(self):
        for _ in range(5):
            r=await self.client.post('/admin/api/login',json={'name':'viewer','password':'bad','code':'000000'}); self.assertEqual(r.status_code,401)
        r=await self.client.post('/admin/api/login',json={'name':'viewer','password':'bad','code':'000000'}); self.assertEqual(r.status_code,429)
    async def test_viewer_read_settings_denied_write(self):
        a=await self.login('viewer'); self.assertEqual((await self.client.get('/admin/api/settings')).json()['price'],20)
        self.assertEqual((await self.client.patch('/admin/api/settings',json={'price':31,'reason':'fixture change'},headers={'x-csrf-token':a['csrf']})).status_code,403)
        self.assertEqual((await self.client.get('/admin/api/audit')).status_code,403); self.assertEqual((await self.client.get('/admin/api/finance/export')).status_code,403)
        for path in ('dashboard','users','finance','provider','captcha','notifications'):
            r=await self.client.get('/admin/api/'+path);self.assertEqual(r.status_code,200,(path,r.text));self.assertIn("frame-ancestors 'none'",r.headers['content-security-policy']);self.assertEqual(r.headers['cache-control'],'no-store')
    async def test_admin_setting_csrf_origin_cache_and_audit(self):
        a=await self.login('admin'); self.assertEqual((await self.controls.cached_settings(self.store))['price'],20)
        body={'price':31,'paused':True,'reason':'fixture validation'}
        self.assertEqual((await self.client.patch('/admin/api/settings',json=body)).status_code,403)
        self.assertEqual((await self.client.patch('/admin/api/settings',json=body,headers={'origin':'https://external.invalid','x-csrf-token':a['csrf']})).status_code,403)
        r=await self.client.patch('/admin/api/settings',json=body,headers={'x-csrf-token':a['csrf'],'origin':'http://testserver'}); self.assertEqual(r.status_code,200,r.text)
        self.assertEqual((await self.controls.cached_settings(self.store))['price'],31); self.assertEqual((await self.store.settings())['paused'],1)
        audit=(await self.client.get('/admin/api/audit')).json()['items']; self.assertEqual(audit[0]['action'],'settings.change'); self.assertEqual(audit[0]['reason'],'fixture validation'); self.assertEqual(audit[0]['actor'],'admin')
        self.assertEqual((await self.client.post('/admin/api/provider/test',json={'reason':'fixture check'},headers={'x-csrf-token':a['csrf']})).status_code,200)
    async def test_adjustment_history_export_and_idempotency(self):
        await self.store.credit('test-adminfixture',100,'test-seed'); a=await self.login('superadmin'); headers={'x-csrf-token':a['csrf']}
        body={'units':20,'reason':'=fixture simulation','request_key':uuid.uuid4().hex}
        p='/admin/api/users/test-adminfixture/adjust'
        self.assertTrue((await self.client.post(p,json=body,headers=headers)).json()['changed']); self.assertFalse((await self.client.post(p,json=body,headers=headers)).json()['changed'])
        self.assertEqual(await self.store.balance('test-adminfixture'),{'available':120,'held':0}); self.assertEqual((await self.store.audit())['ledger_mismatches'],0)
        u=(await self.client.get('/admin/api/users/test-adminfixture')).json(); self.assertEqual(len(u['ledger']),2)
        self.assertEqual((await self.client.get('/admin/api/users?q=test-admin')).json()['items'][0]['id'],'test-adminfixture')
        r=await self.client.get('/admin/api/finance/export'); self.assertEqual(r.status_code,200); self.assertIn("'=fixture simulation",r.text)
        self.assertEqual(len((await self.client.get('/admin/api/finance?kind=admin_adjust')).json()['items']),1)
    async def test_admin_cannot_adjust_and_disabled_config(self):
        a=await self.login('admin'); r=await self.client.post('/admin/api/users/test-a/adjust',json={'units':20,'reason':'fixture','request_key':uuid.uuid4().hex},headers={'x-csrf-token':a['csrf']});self.assertEqual(r.status_code,403)
        app.state.admin=None;self.assertEqual((await self.client.get('/admin/api/settings')).status_code,404)

    async def test_emergency_rbac_audit_and_no_plaintext(self):
        from cryptography.fernet import Fernet
        await self.store.credit('test-emergency',100,'test-seed')
        await self.store.submit('test-emergency','batch',['fixture-alpha'])
        a=await self.login('admin')
        path='/admin/api/settings/emergency-stop'
        self.assertEqual((await self.client.post(path,json={'reason':'fixture stop'},headers={'x-csrf-token':a['csrf']})).status_code,403)
        a=await self.login('superadmin'); headers={'x-csrf-token':a['csrf']}
        with patch.dict(os.environ,{'CHECKER_AUDIT_FERNET_KEY':Fernet.generate_key().decode()}):
            res=await self.client.post(path,json={'reason':'fixture 123456789012'},headers=headers)
        self.assertEqual(res.status_code,200,res.text)
        self.assertEqual(res.json()['released_tasks'],1)
        entries=(await self.client.get('/admin/api/audit')).json()['items']
        self.assertEqual(entries[0]['action'],'emergency.stop')
        self.assertNotIn('123456789012',str(entries)); self.assertNotIn('ip_ciphertext',str(entries)); self.assertNotIn('127.0.0.1',str(entries))
        self.assertEqual((await self.client.post('/admin/api/settings/emergency-reset',json={'reason':'fixture reset'},headers=headers)).json(),{'paused':True,'emergency':False})
        self.assertEqual((await self.store.settings())['paused'],1)
        response=await self.client.post('/admin/api/settings/emergency-stop',json={'reason':'123456789012'*30},headers=headers)
        self.assertEqual(response.status_code,422); self.assertNotIn('123456789012',response.text)

    async def test_block_controls_existing_work_and_pagination(self):
        from checker.core import InvalidRequest
        from checker.providers import Status
        account='test-controls'
        await self.store.credit(account,1000,'seed-controls')
        b=await self.store.submit(account,'before',['fixture-alpha'])
        viewer=await self.login('viewer')
        path=f'/admin/api/users/{account}/controls'
        self.assertEqual((await self.client.patch(path,json={'blocked':True,'reason':'test restriction'},headers={'x-csrf-token':viewer['csrf']})).status_code,403)
        a=await self.login('admin'); headers={'x-csrf-token':a['csrf']}
        self.assertEqual((await self.client.patch(path,json={'blocked':True,'batch_limit':1,'reason':'test restriction'},headers=headers)).status_code,200)
        with self.assertRaises(InvalidRequest): await self.store.submit(account,'blocked',['fixture-alpha'])
        self.assertEqual(await self.store.submit(account,'before',['fixture-alpha']),b)
        self.assertTrue(await self.store.finish(await self.store.claim(),Status.OK))
        self.assertEqual((await self.store.report(account,b))['complete'],1)
        self.assertEqual((await self.client.patch(path,json={'blocked':False,'batch_limit':1,'reason':'test release'},headers=headers)).status_code,200)
        with self.assertRaises(InvalidRequest): await self.store.submit(account,'large',['fixture-alpha','fixture-beta'])
        for i in range(6):
            await self.store.submit(account,f'page-{i}',['fixture-alpha'])
            await self.store.finish(await self.store.claim(),Status.OK)
        for i in range(51): await self.store.credit(account,1,f'pagecredit-{i}')
        p=f'/admin/api/users/{account}'
        first=(await self.client.get(p)).json(); second=(await self.client.get(p+'?ledger_page=1&history_page=1')).json()
        self.assertTrue(first['ledger_has_next']);self.assertTrue(first['history']['has_next'])
        self.assertEqual(len(first['ledger']),50);self.assertEqual(len(second['history']['items']),2)
        self.assertFalse(set(x['id'] for x in first['history']['items']) & set(x['id'] for x in second['history']['items']))
        audit=(await self.client.get('/admin/api/audit')).json()['items']
        self.assertEqual(sum(r['action']=='account.controls' for r in audit),2)
        self.assertEqual(await self.store.audit(),{'ledger_mismatches':0,'hold_mismatches':0})

    async def test_restrictive_hot_settings(self):
        from checker.core import InvalidRequest
        from checker.providers import Status
        a=await self.login('admin'); headers={'x-csrf-token':a['csrf']}
        await self.store.credit('test-a',100,'seed-a');await self.store.credit('test-b',100,'seed-b')
        await self.store.submit('test-a','accepted',['fixture-alpha'])
        self.assertEqual((await self.controls.cached_settings(self.store))['max_batch'],5)
        path='/admin/api/settings'
        res=await self.client.patch(path,json={'maintenance':True,'max_batch':1,'max_running':1,'reason':'restrictive QA setting'},headers=headers)
        self.assertEqual(res.status_code,200,res.text)
        self.assertEqual((await self.controls.cached_settings(self.store))['max_batch'],1)
        with self.assertRaises(InvalidRequest): await self.store.submit('test-b','maintenance',['fixture-alpha'])
        claim=await self.store.claim();self.assertIsNotNone(claim)
        self.assertEqual((await self.client.patch(path,json={'maintenance':False,'reason':'resume admission'},headers=headers)).status_code,200)
        with self.assertRaises(InvalidRequest): await self.store.submit('test-b','too-large',['fixture-alpha','fixture-beta'])
        await self.store.submit('test-b','small',['fixture-alpha']);self.assertIsNone(await self.store.claim())
        await self.store.finish(claim,Status.OK);self.assertIsNotNone(await self.store.claim())
        self.assertEqual((await self.client.patch(path,json={'max_running':3,'reason':'invalid limit'},headers=headers)).status_code,422)
        records=(await self.client.get('/admin/api/audit')).json()['items']
        self.assertTrue(any(x['action']=='settings.change' and x['target']=='max_batch:5->1' for x in records))

    async def test_runtime_settings_audit_hot_reload_and_validation(self):
        from checker.stack.db import one, now
        from checker.core import InvalidRequest
        from checker.providers import Status
        from checker.stack.streams import Worker
        from unittest.mock import AsyncMock
        await self.store.credit('test-policy',100,'seed')
        a=await self.login('admin'); headers={'x-csrf-token':a['csrf']}
        await self.controls.cached_settings(self.store)
        payload={'credit_min':10,'credit_max':60,'per_user_running':2,'provider_timeout_ms':100,
                 'task_timeout_ms':1500,'captcha_timeout_ms':1200,'task_retry_attempts':2,
                 'task_retry_base_ms':200,'task_retry_max_ms':500,'notify_retry_attempts':2,
                 'notify_retry_base_ms':1000,'notify_retry_max_ms':3000,
                 'notification_types':{'worker_missing':False},'reason':'QA policy update'}
        r=await self.client.patch('/admin/api/settings',json=payload,headers=headers)
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual((await self.controls.cached_settings(self.store))['credit_min'],10)
        self.assertEqual(r.json()['notify_worker_missing'],0)
        for bad in ({'credit_min':61},{'provider_timeout_ms':2000},{'task_retry_base_ms':600},{'notification_types':{'unknown':True}}):
            r=await self.client.patch('/admin/api/settings',json={**bad,'reason':'invalid policy'},headers=headers)
            self.assertEqual(r.status_code,422,r.text)
        with self.assertRaises(InvalidRequest): await self.store.credit('test-other',61,'large')
        with self.assertRaises(InvalidRequest): await self.store.credit('test-other',9,'small')
        await self.store.credit('test-other',20,'valid')
        batch=await self.store.submit('test-policy','twice',['fixture-alpha','fixture-beta'])
        x=await self.store.claim(); y=await self.store.claim()
        self.assertIsNotNone(x); self.assertIsNotNone(y); self.assertIsNone(await self.store.claim())
        async with self.store.engine.connect() as c:
            expires=(await one(c,'SELECT expires FROM tasks WHERE id=:id',id=x.id))['expires']
            self.assertLessEqual(expires-now(),1500)
        await self.store.finish(x,Status.OK); await self.store.finish(y,Status.OK)
        await self.store.submit('test-other','retry',['fixture-alpha'])
        worker=Worker(self.store,self.streams,'mock')
        async def slow(*args):
            await asyncio.sleep(.5)
        worker.provider.check=AsyncMock(side_effect=slow)
        self.assertTrue(await worker.step())
        async with self.store.engine.connect() as c:
            task=await one(c,"SELECT state,available_at,attempts FROM tasks WHERE state='queued'")
            self.assertEqual(task['attempts'],1); self.assertGreater(task['available_at'],now())
        self.assertIsNone(await self.store.claim())
        async with self.store.engine.begin() as c:
            await execute(c,"UPDATE tasks SET available_at=0 WHERE state='queued'")
        self.assertTrue(await worker.step())
        async with self.store.engine.connect() as c:
            task=await one(c,"SELECT result,attempts FROM tasks WHERE result='UNAVAILABLE'")
            self.assertEqual(task['attempts'],2)
        entries=(await self.client.get('/admin/api/audit')).json()['items']
        targets={entry['target'] for entry in entries if entry['action']=='settings.change'}
        self.assertIn('credit_min:1->10',targets); self.assertIn('notify_worker_missing:1->0',targets)
        self.assertIn('task_retry_attempts:3->2',targets)
        self.assertTrue(all(entry['actor']=='admin' for entry in entries if entry['action']=='settings.change'))

    async def test_external_payment_reporting_and_reconcile_permissions(self):
        from unittest.mock import Mock,AsyncMock
        app.state.payments=None; app.state.payments_config_error=False
        viewer=await self.login('viewer')
        self.assertEqual((await self.client.get('/admin/api/payments')).status_code,200)
        self.assertEqual((await self.client.get('/admin/api/payments/export')).status_code,403)
        self.assertEqual((await self.client.post('/admin/api/payments/reconcile',json={'reason':'review receipts'},headers={'x-csrf-token':viewer['csrf']})).status_code,403)
        admin=await self.login('admin'); headers={'x-csrf-token':admin['csrf']}
        self.assertEqual((await self.client.get('/admin/api/payments?status=unknown')).status_code,422)
        self.assertEqual((await self.client.post('/admin/api/payments/reconcile',json={'reason':'review receipts'},headers=headers)).status_code,409)
        service=Mock(); service.providers={'cryptobot':object()}
        service.reconcile=AsyncMock(return_value={'checked':1,'review':0,'errors':0,'paid':1,'unresolved':0})
        app.state.payments=service
        try:
            self.assertEqual((await self.client.post('/admin/api/payments/reconcile',json={'reason':'review receipts'})).status_code,403)
            r=await self.client.post('/admin/api/payments/reconcile',json={'reason':'review receipts'},headers=headers)
            self.assertEqual(r.status_code,200,r.text); service.reconcile.assert_awaited_once_with(limit=2)
            csv=await self.client.get('/admin/api/payments/export')
            self.assertEqual(csv.status_code,200); self.assertIn('environment',csv.text)
            self.assertNotIn('pay_url',csv.text);self.assertNotIn('customer_ref',csv.text)
            entries=(await self.client.get('/admin/api/audit')).json()['items']
            self.assertIn('payment.reconcile',{e['action'] for e in entries})
            self.assertIn('payment.export',{e['action'] for e in entries})
        finally: app.state.payments=None
