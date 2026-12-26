"""Application boundary: all state mutations use existing Store/ledger."""
import asyncio
import hashlib
import hmac
from ..core import Store, InvalidRequest
from ..providers import FIXTURES, StubProvider, MockProvider
from ..worker import drain
from .config import Config

WELCOME_CREDITS=100

class AccessDenied(PermissionError): pass

class TestService:
    def __init__(self, store: Store, config: Config):
        self.store=store; self.config=config
        self.provider=StubProvider() if config.mode=='stub' else MockProvider()
        self._drain_lock=asyncio.Lock()

    def allows(self, uid):
        return type(uid) is int and uid in self.config.allowed_users

    def _account(self, uid):
        if not self.allows(uid): raise AccessDenied('not an allowlisted tester')
        # Avoid storing raw Telegram ID. 56 hex characters fit Store length constraints.
        digest=hmac.new(self.config.identity_key,str(uid).encode(),hashlib.sha256).hexdigest()[:56]
        return 'test-'+digest

    async def open_account(self, uid):
        account=self._account(uid)
        await asyncio.to_thread(self.store.credit,account,WELCOME_CREDITS,'welcome-'+account[5:])
        return await asyncio.to_thread(self.store.balance,account)

    async def balance(self, uid):
        return await asyncio.to_thread(self.store.balance,self._account(uid))

    async def price(self, uid):
        self._account(uid)
        settings=await asyncio.to_thread(self.store.settings)
        return settings['price']

    def normalize(self, text):
        if not isinstance(text,str) or len(text)>256: raise InvalidRequest('Допустимы только тестовые строки из списка.')
        lines=[line.strip().lower() for line in text.splitlines() if line.strip()]
        if not 1<=len(lines)<=self.config.max_batch or any(line not in FIXTURES for line in lines):
            raise InvalidRequest('Допустимы только тестовые строки из списка.')
        if len(set(lines))!=len(lines): raise InvalidRequest('В пакете есть повторяющиеся тестовые строки.')
        return lines

    async def submit(self, uid, message_id, text):
        account=self._account(uid)
        if type(message_id) is not int or not 1<=message_id<2**63: raise InvalidRequest('Недопустимый ID сообщения.')
        fixtures=self.normalize(text)
        await self.open_account(uid)
        return await asyncio.to_thread(self.store.submit,account,f'tg-{message_id}',fixtures)

    async def report(self,uid,batch):
        return await asyncio.to_thread(self.store.report,self._account(uid),batch)

    async def history(self,uid,page=0):
        return await asyncio.to_thread(self.store.history,self._account(uid),page=page)

    async def sweep(self):
        async with self._drain_lock:
            await drain(self.store,self.provider,concurrency=2)

    async def worker_loop(self):
        while True:
            await self.sweep()
            await asyncio.sleep(self.config.worker_interval)
