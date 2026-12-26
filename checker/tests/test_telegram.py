import asyncio
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock,Mock
from checker.core import Store, InvalidRequest, InsufficientCredits, Conflict
from checker.providers import FIXTURES
from checker.telegram.config import Config
from checker.telegram.service import TestService,AccessDenied
from checker.telegram.controller import Controller,MENU

class ServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp=TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.store=Store(Path(tmp.name)/'db')
        self.config=Config('fake',frozenset({101,102}),b'x'*32,mode='mock')
        self.service=TestService(self.store,self.config)
    async def test_access_and_idempotent_account(self):
        with self.assertRaises(AccessDenied): await self.service.open_account(999)
        await asyncio.gather(*(self.service.open_account(101) for _ in range(10)))
        self.assertEqual(await self.service.balance(101),{'available':100,'held':0})
    async def test_normalize_dedup_validation(self):
        self.assertEqual(self.service.normalize(' FIXTURE-ALPHA\n\n fixture-beta '),['fixture-alpha','fixture-beta'])
        for data in ['fixture-alpha\nFIXTURE-ALPHA','1234567890123456','fixture-alpha\ninvalid','', ' '*257]:
            with self.assertRaises(InvalidRequest): await self.service.submit(101,1,data)
        self.assertEqual(await self.service.balance(101),{'available':0,'held':0})
    async def test_five_fixture_batch_and_order(self):
        fixtures=list(reversed(FIXTURES)); key=await self.service.submit(101,1,'\n'.join(fixtures))
        self.assertEqual(await self.service.balance(101),{'available':0,'held':100})
        await self.service.sweep()
        report=await self.service.report(101,key)
        self.assertEqual([t['fixture'] for t in report['tasks']],fixtures)
        self.assertEqual(report['spent'],80); self.assertEqual(report['complete'],5)
        self.assertEqual(await self.service.balance(101),{'available':20,'held':0})
        self.assertEqual(self.store.audit(),{'ledger_mismatches':0,'hold_mismatches':0})
    async def test_two_concurrent_batches(self):
        text='\n'.join(list(FIXTURES)[:3])
        results=await asyncio.gather(self.service.submit(101,1,text),self.service.submit(101,2,text),return_exceptions=True)
        self.assertEqual(sum(isinstance(x,str) for x in results),1)
        self.assertEqual(sum(isinstance(x,InsufficientCredits) for x in results),1)
        self.assertEqual(await self.service.balance(101),{'available':40,'held':60})
        await self.service.sweep(); self.assertEqual(self.store.audit(),{'ledger_mismatches':0,'hold_mismatches':0})
    async def test_unavailable_release(self):
        key=await self.service.submit(101,1,'fixture-gamma'); await self.service.sweep()
        self.assertEqual((await self.service.report(101,key))['spent'],0)
        self.assertEqual(await self.service.balance(101),{'available':100,'held':0})
    async def test_message_idempotency(self):
        results=await asyncio.gather(*(self.service.submit(101,1,'fixture-alpha') for _ in range(10)))
        self.assertEqual(len(set(results)),1)
        self.assertEqual((await self.service.balance(101))['held'],20)
        with self.assertRaises(Conflict): await self.service.submit(101,1,'fixture-beta')
        await self.service.sweep()
        self.assertEqual((await self.service.balance(101))['available'],80)
    async def test_history_isolation_and_pagination(self):
        for i in range(7):
            await self.service.submit(101,i+1,'fixture-gamma'); await self.service.sweep()
        await self.service.submit(102,1,'fixture-gamma')
        first=await self.service.history(101,0); second=await self.service.history(101,1)
        self.assertEqual(len(first['items']),5); self.assertEqual(len(second['items']),2)
        self.assertTrue(first['has_next']); self.assertFalse(second['has_next'])
        self.assertFalse({x['id'] for x in first['items']} & {x['id'] for x in second['items']})
        self.assertEqual(len((await self.service.history(102))['items']),1)
        with self.assertRaises(InvalidRequest): await self.service.report(102,first['items'][0]['id'])
    async def test_dynamic_price(self):
        a=await self.service.submit(101,1,'fixture-alpha'); self.store.settings(price=30)
        self.assertEqual(await self.service.price(101),30)
        b=await self.service.submit(101,2,'fixture-beta'); await self.service.sweep()
        self.assertEqual((await self.service.report(101,a))['spent'],20)
        self.assertEqual((await self.service.report(101,b))['spent'],30)

class ControllerTests(unittest.IsolatedAsyncioTestCase):
    async def test_menu_and_mocked_service(self):
        service=Mock(); service.open_account=AsyncMock(return_value={'available':100,'held':0}); service.price=AsyncMock(return_value=20)
        controller=Controller(service)
        self.assertEqual(len(MENU),6); self.assertIn('100',await controller.balance(1)); self.assertIn('20',await controller.check_prompt(1))
        self.assertIn('отключены',await controller.topup(1)); self.assertIn('тестовый режим',await controller.start(1))
    async def test_one_progress_and_final_same_message(self):
        service=Mock(); service.submit=AsyncMock(return_value='batch'); service.balance=AsyncMock(return_value={'available':80})
        service.report=AsyncMock(side_effect=[{'complete':0,'total':1},{'complete':1,'total':1,'spent':20,'tasks':[{'fixture':'fixture-alpha','result':'OK'}]}])
        send=AsyncMock(return_value='message'); edit=AsyncMock()
        await Controller(service,interval=.001).batch(1,2,'fixture-alpha',send,edit)
        self.assertEqual(send.await_count,1); self.assertEqual(edit.await_count,2)
        self.assertTrue(all(call.args[0]=='message' for call in edit.await_args_list)); self.assertIn('•••• lpha',edit.await_args.args[1]); self.assertNotIn('fixture-alpha',edit.await_args.args[1])
    async def test_rejected_batch_no_report(self):
        service=Mock(); service.submit=AsyncMock(side_effect=InsufficientCredits()); service.report=AsyncMock()
        send=AsyncMock(); edit=AsyncMock()
        await Controller(service).batch(1,2,'fixture-alpha',send,edit)
        self.assertIn('Недостаточно',send.await_args.args[0]); edit.assert_not_awaited(); service.report.assert_not_awaited()
    async def test_timeout_keeps_batch_in_queue(self):
        service=Mock(); service.submit=AsyncMock(return_value='batch'); service.report=AsyncMock(return_value={'complete':0,'total':1})
        send=AsyncMock(return_value='message'); edit=AsyncMock()
        await Controller(service,wait_seconds=.003,interval=.001).batch(1,2,'fixture-alpha',send,edit)
        self.assertEqual(send.await_count,1); self.assertIn('очереди',edit.await_args.args[1]); self.assertEqual(edit.await_count,2)

if __name__=='__main__': unittest.main()
