import asyncio
from concurrent.futures import ThreadPoolExecutor
import tempfile
import subprocess
import sys
import time
import unittest
from pathlib import Path
from checker.core import Store, InvalidRequest, InsufficientCredits, Conflict
from checker.providers import FIXTURES, Status, StubProvider, MockProvider, BrowserProviderStub, CaptchaSolverStub
from checker.worker import drain,run_one

class CoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'tests.db'; self.s=Store(self.path)
        self.a='test-one'; self.s.credit(self.a,100,'initial')
    def test_batch_5_one_unavailable(self):
        # Four billable fixture outcomes (three OK and one RISK).
        b=self.s.submit(self.a,'batch',list(FIXTURES)); asyncio.run(drain(self.s,MockProvider()))
        r=self.s.report(self.a,b); self.assertEqual(r['spent'],80); self.assertEqual(r['complete'],5)
        self.assertEqual([x['fixture'] for x in r['tasks']],list(FIXTURES)); self.assertEqual(self.s.balance(self.a),{'available':20,'held':0})
        self.assertEqual(self.s.audit(),{'ledger_mismatches':0,'hold_mismatches':0})
    def test_concurrent_holds(self):
        def submit(i):
            try: self.s.submit(self.a,f'b{i}',['fixture-alpha']); return True
            except InsufficientCredits: return False
        with ThreadPoolExecutor(12) as pool: accepted=sum(pool.map(submit,range(40)))
        self.assertEqual(accepted,5); self.assertEqual(self.s.balance(self.a),{'available':0,'held':100}); self.assertEqual(self.s.audit()['hold_mismatches'],0)
    def test_duplicate_credit(self):
        with ThreadPoolExecutor(10) as pool: results=list(pool.map(lambda _:self.s.credit(self.a,20,'same'),range(10)))
        self.assertEqual(sum(results),1); self.assertEqual(self.s.balance(self.a)['available'],120)
        with self.assertRaises(Conflict): self.s.credit(self.a,21,'same')
    def test_duplicate_batch(self):
        with ThreadPoolExecutor(10) as pool: ids=list(pool.map(lambda _:self.s.submit(self.a,'same',['fixture-alpha']),range(10)))
        self.assertEqual(len(set(ids)),1); self.assertEqual(self.s.balance(self.a)['held'],20)
        with self.assertRaises(Conflict): self.s.submit(self.a,'same',['fixture-beta'])
    def test_duplicate_fixture_rejected(self):
        with self.assertRaises(InvalidRequest): self.s.submit(self.a,'b',['fixture-alpha']*2)
        self.assertEqual(self.s.balance(self.a)['held'],0)
    def test_closed_catalogue(self):
        for value in ('arbitrary-string', 'fixture-alpha other','1234567890',''):
            with self.assertRaises(InvalidRequest): self.s.submit(self.a,'b',[value])
        self.assertEqual(self.s.balance(self.a)['available'],100)
    def test_recovery_restart_and_stale_lease(self):
        b=self.s.submit(self.a,'b',['fixture-alpha']); old=self.s.claim()
        restarted=Store(self.path); self.assertEqual(restarted.recover(now_ms=int(time.time()*1000)+31000),1)
        new=restarted.claim(); self.assertNotEqual(old.lease,new.lease)
        self.assertFalse(restarted.finish(old,Status.OK)); self.assertTrue(restarted.finish(new,Status.OK))
        self.assertFalse(restarted.finish(new,Status.OK)); self.assertEqual(restarted.report(self.a,b)['spent'],20)
        self.assertEqual(restarted.balance(self.a),{'available':80,'held':0})
    def test_abrupt_process_exit(self):
        b=self.s.submit(self.a,'b',['fixture-alpha'])
        child=subprocess.run([sys.executable,'-c',
            'import os,sys; from checker.core import Store; assert Store(sys.argv[1]).claim(); os._exit(17)',str(self.path)],check=False)
        self.assertEqual(child.returncode,17)
        restarted=Store(self.path)
        self.assertEqual(restarted.balance(self.a)['held'],20)
        self.assertEqual(restarted.recover(now_ms=int(time.time()*1000)+31000),1)
        asyncio.run(drain(restarted,StubProvider()))
        self.assertEqual(restarted.report(self.a,b)['complete'],1)
        self.assertEqual(restarted.balance(self.a),{'available':100,'held':0})

    def test_exhausted_lease_releases(self):
        b=self.s.submit(self.a,'b',['fixture-alpha']); self.s.claim()
        self.s.recover(now_ms=int(time.time()*1000)+31000,max_attempts=1)
        self.assertEqual(self.s.report(self.a,b)['tasks'][0]['result'],'UNAVAILABLE'); self.assertEqual(self.s.balance(self.a),{'available':100,'held':0})
    def test_stub_and_browser_stub_release(self):
        for i,p in enumerate((StubProvider(),BrowserProviderStub())):
            b=self.s.submit(self.a,f'b{i}',['fixture-alpha']); asyncio.run(run_one(self.s,p))
            self.assertEqual(self.s.report(self.a,b)['spent'],0); self.assertEqual(self.s.balance(self.a),{'available':100,'held':0})
    def test_timeout_and_exception_release(self):
        class Timeout:
            async def check(self,*args): await asyncio.sleep(.2)
        class Error:
            async def check(self,*args): raise RuntimeError('test failure')
        for i,p in enumerate((Timeout(),Error())):
            b=self.s.submit(self.a,f'b{i}',['fixture-alpha']); asyncio.run(run_one(self.s,p,timeout=.01))
            self.assertEqual(self.s.report(self.a,b)['tasks'][0]['result'],'UNAVAILABLE')
        self.assertEqual(self.s.balance(self.a),{'available':100,'held':0})
    def test_price_snapshot(self):
        b=self.s.submit(self.a,'old',['fixture-alpha']); self.s.settings(price=30)
        c=self.s.submit(self.a,'new',['fixture-alpha']); asyncio.run(drain(self.s,MockProvider()))
        self.assertEqual(self.s.report(self.a,b)['spent'],20); self.assertEqual(self.s.report(self.a,c)['spent'],30)
    def test_pause(self):
        b=self.s.submit(self.a,'old',['fixture-alpha']); self.s.settings(paused=True)
        self.assertIsNone(self.s.claim())
        with self.assertRaises(InvalidRequest): self.s.submit(self.a,'new',['fixture-alpha'])
        self.s.settings(paused=False); asyncio.run(drain(self.s,StubProvider())); self.assertEqual(self.s.report(self.a,b)['complete'],1)
    def test_account_boundary(self):
        b=self.s.submit(self.a,'b',['fixture-alpha'])
        with self.assertRaises(InvalidRequest): self.s.report('test-two',b)
    def test_money_float_rejected(self):
        with self.assertRaises(InvalidRequest): self.s.credit(self.a,1.5,'float')
        with self.assertRaises(InvalidRequest): self.s.settings(price=True)
    def test_captcha_disabled(self):
        with self.assertRaises(NotImplementedError): asyncio.run(CaptchaSolverStub().solve(b'local'))
        self.assertFalse(asyncio.run(CaptchaSolverStub().healthcheck()))
    def test_not_external_provider(self):
        with self.assertRaises(ValueError): asyncio.run(drain(self.s,BrowserProviderStub()))

if __name__=='__main__': unittest.main()
