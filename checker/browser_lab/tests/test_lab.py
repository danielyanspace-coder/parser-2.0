import os,unittest
from unittest.mock import AsyncMock,Mock,patch
from playwright.async_api import TimeoutError as PlaywrightTimeout
from checker.providers import CheckContext,Status,BrowserProviderStub,CaptchaSolverStub
from checker.browser_lab.lab import FixtureBrowserLab

ENABLED=os.getenv('CHECKER_RUN_BROWSER_FIXTURES')=='1'

class GuardTests(unittest.TestCase):
    def test_explicit_opt_in(self):
        with patch.dict(os.environ,{'CHECKER_RUN_BROWSER_FIXTURES':'0'}):
            with self.assertRaises(RuntimeError): FixtureBrowserLab()

@unittest.skipUnless(ENABLED,'explicit local browser fixture opt-in required')
class MockTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.lab=FixtureBrowserLab()
        self.browser=Mock(); self.browser.is_connected.return_value=True
        self.ctx=Mock(); self.ctx.close=AsyncMock(); self.page=Mock(); self.page.set_content=AsyncMock(); self.ctx.new_page=AsyncMock(return_value=self.page)
        self.browser.new_context=AsyncMock(return_value=self.ctx); self.lab._browser=self.browser
        self.blocked_route=Mock(); self.blocked_route.abort=AsyncMock()
        async def route(pattern,callback):
            self.assertEqual(pattern,'**/*'); await callback(self.blocked_route)
        self.ctx.route=AsyncMock(side_effect=route)
        self.challenge=Mock(is_visible=AsyncMock(return_value=False)); self.select=Mock(select_option=AsyncMock()); self.submit=Mock(click=AsyncMock()); self.result=Mock(wait_for=AsyncMock(),inner_text=AsyncMock(return_value='OK'))
        self.page.locator.side_effect={'#challenge-marker':self.challenge,'#fixture':self.select,'#run':self.submit,'#result':self.result}.__getitem__
    async def test_three_contract_statuses_and_block_network(self):
        for status in Status:
            self.result.inner_text.return_value=status.value
            output=await self.lab.check('fixture-alpha',CheckContext(1)); self.assertEqual(output.status,status); self.assertGreaterEqual(output.duration_ms,0)
        self.assertEqual(self.lab.counts.completed,3); self.assertEqual(self.ctx.close.await_count,3); self.assertEqual(self.blocked_route.abort.await_count,3)
        self.browser.new_context.assert_awaited_with(service_workers='block',accept_downloads=False)
    async def test_reject_unknown_payload_before_browser(self):
        output=await self.lab.check('arbitrary data',CheckContext(1)); self.assertEqual(output.status,Status.UNAVAILABLE); self.assertEqual(self.lab.counts.invalid,1); self.browser.new_context.assert_not_awaited()
    async def test_challenge_stops_without_submit_or_solving(self):
        self.challenge.is_visible.return_value=True
        with patch.object(CaptchaSolverStub,'solve',new_callable=AsyncMock) as solver:
            output=await self.lab.check('fixture-alpha',CheckContext(1))
            self.assertEqual(output.status,Status.UNAVAILABLE); self.assertEqual(self.lab.counts.challenges,1)
            self.select.select_option.assert_not_awaited(); self.submit.click.assert_not_awaited(); solver.assert_not_awaited(); self.ctx.close.assert_awaited_once()
    async def test_timeout_and_invalid_result(self):
        self.result.wait_for.side_effect=PlaywrightTimeout('fixture timeout')
        self.assertEqual((await self.lab.check('fixture-alpha',CheckContext(1))).status,Status.UNAVAILABLE)
        self.assertEqual(self.lab.counts.timeouts,1)
        self.result.wait_for.side_effect=None; self.result.inner_text.return_value='invalid'
        self.assertEqual((await self.lab.check('fixture-alpha',CheckContext(2))).status,Status.UNAVAILABLE)
        self.assertEqual(self.lab.counts.errors,1); self.assertEqual(self.ctx.close.await_count,2)
    async def test_production_stubs_still_disabled(self):
        with self.assertRaises(NotImplementedError): await BrowserProviderStub().check('fixture-alpha',CheckContext(1))
        with self.assertRaises(NotImplementedError): await CaptchaSolverStub().solve(b'local-fixture')

@unittest.skipUnless(ENABLED,'explicit local browser fixture opt-in required')
class BrowserTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_browser_all_three_statuses_and_shutdown(self):
        async with FixtureBrowserLab() as lab:
            self.assertTrue(await lab.healthcheck())
            for i,(fixture,expected) in enumerate((('fixture-alpha',Status.OK),('fixture-beta',Status.RISK),('fixture-gamma',Status.UNAVAILABLE))):
                output=await lab.check(fixture,CheckContext(i)); self.assertEqual(output.status,expected,output); print(f'FIXTURE {fixture} status={output.status} duration_ms={output.duration_ms}',flush=True)
            self.assertEqual(lab.counts.completed,3)
        self.assertFalse(await lab.healthcheck())
    async def test_real_browser_challenge_timeout_malformed(self):
        for fault in ('challenge','timeout','malformed'):
            async with FixtureBrowserLab(scenario=fault,timeout_ms=600) as lab:
                output=await lab.check('fixture-alpha',CheckContext(1)); self.assertEqual(output.status,Status.UNAVAILABLE,output)
                counter={'challenge':'challenges','timeout':'timeouts','malformed':'errors'}[fault]
                self.assertEqual(getattr(lab.counts,counter),1,output)
                print(f'FIXTURE fault={fault} status={output.status} duration_ms={output.duration_ms}',flush=True)
