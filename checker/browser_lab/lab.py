"""Opt-in, non-networked Playwright check of our own static HTML only.

This test helper implements the result contract but is deliberately not a
provider selectable by the deployed bot/worker. It has no URL or selector
configuration, arbitrary data fields, browser identity modifications, proxy
settings, or CAPTCHA interaction. A fixture challenge causes an immediate
UNAVAILABLE. External connections from the browser context are aborted.
"""
import asyncio,os
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from ..providers import FIXTURES,CheckContext,CheckResult,Status

@dataclass(slots=True)
class Counts:
    completed:int=0
    invalid:int=0
    challenges:int=0
    timeouts:int=0
    errors:int=0

class FixtureBrowserLab:
    def __init__(self,*,timeout_ms=1500,scenario='normal'):
        if os.getenv('CHECKER_RUN_BROWSER_FIXTURES')!='1': raise RuntimeError('explicit local fixture test opt-in required')
        if type(timeout_ms) is not int or not 100<=timeout_ms<=5000: raise ValueError('local test timeout must be 100–5000 ms')
        if scenario not in ('normal','challenge','timeout','malformed'): raise ValueError('fixed fixture scenario required')
        self.timeout_ms=timeout_ms; self.scenario=scenario; self.counts=Counts(); self._pw=None; self._browser=None
        self._html=Path(__file__).with_name('fixture.html').read_text(encoding='utf-8')
        self._lock=asyncio.Lock()
    async def __aenter__(self):
        from playwright.async_api import async_playwright
        self._pw=await async_playwright().start()
        try:
            # Local test runner only: no proxy, identity rotation or shared contexts.
            args=['--no-proxy-server','--disable-dev-shm-usage']
            executable=os.getenv('CHECKER_FIXTURE_BROWSER_EXECUTABLE')
            options={'headless':True,'args':args}
            if executable: options['executable_path']=executable
            self._browser=await self._pw.chromium.launch(**options)
            return self
        except BaseException:
            await self._pw.stop(); self._pw=None; raise
    async def __aexit__(self,exc_type,exc,tb):
        async with self._lock:
            try:
                if self._browser: await self._browser.close()
            finally:
                self._browser=None
                if self._pw: await self._pw.stop(); self._pw=None
    async def healthcheck(self): return bool(self._browser and self._browser.is_connected())
    async def check(self,payload,context:CheckContext):
        from playwright.async_api import TimeoutError as PlaywrightTimeout
        start=perf_counter()
        def result(status,details): return CheckResult(status,details,int((perf_counter()-start)*1000))
        if type(payload) is not str or payload not in FIXTURES:
            self.counts.invalid+=1; return result(Status.UNAVAILABLE,'not a permitted synthetic scenario')
        async with self._lock:
            if not await self.healthcheck():
                self.counts.errors+=1; return result(Status.UNAVAILABLE,'local browser unavailable')
            browser_context=None
            try:
                async with asyncio.timeout(self.timeout_ms/1000+1):
                    browser_context=await self._browser.new_context(service_workers='block',accept_downloads=False)
                    async def deny(route): await route.abort()
                    await browser_context.route('**/*',deny)
                    page=await browser_context.new_page()
                    await page.set_content(self._html,timeout=self.timeout_ms)
                    # Only fixed fault modes, locally applied to the supplied fixture HTML.
                    if self.scenario=='challenge': await page.locator('#challenge-marker').evaluate('(node) => { node.hidden = false; }')
                    elif self.scenario in ('timeout','malformed'):
                        await page.locator('body').evaluate('(node, mode) => { node.dataset.testMode = mode; }',self.scenario)
                    if await page.locator('#challenge-marker').is_visible():
                        self.counts.challenges+=1; return result(Status.UNAVAILABLE,'fixture challenge present; stopped without solving')
                    await page.locator('#fixture').select_option(payload,timeout=self.timeout_ms)
                    await page.locator('#run').click(timeout=self.timeout_ms)
                    output=page.locator('#result')
                    await output.wait_for(state='visible',timeout=self.timeout_ms)
                    raw=await output.inner_text(timeout=self.timeout_ms)
                    try: status=Status(raw.strip())
                    except ValueError:
                        self.counts.errors+=1; return result(Status.UNAVAILABLE,'invalid local fixture output')
                    self.counts.completed+=1
                    return result(status,'local synthetic fixture; no real risk signal')
            except (TimeoutError,PlaywrightTimeout):
                self.counts.timeouts+=1; return result(Status.UNAVAILABLE,'local fixture timed out')
            except Exception:
                self.counts.errors+=1; return result(Status.UNAVAILABLE,'local fixture browser error')
            finally:
                if browser_context:
                    try: await browser_context.close()
                    except Exception: self.counts.errors+=1
