from ..telegram.service import TestService,WELCOME_CREDITS
from ..core import InvalidRequest

class PGTestService(TestService):
    """Existing controller contract, async PG/Redis, same allowlist & fixture parser."""
    def __init__(self,store,config,stream,controls):
        super().__init__(store,config); self.stream=stream; self.controls=controls
    async def open_account(self,uid):
        a=self._account(uid); await self.store.credit(a,WELCOME_CREDITS,'welcome-'+a[5:],welcome=True); return await self.store.balance(a)
    async def balance(self,uid): return await self.store.balance(self._account(uid))
    async def price(self,uid):
        self._account(uid); return (await self.controls.cached_settings(self.store))['price']
    async def submit(self,uid,message_id,text):
        a=self._account(uid)
        if type(message_id) is not int or not 1<=message_id<2**63: raise InvalidRequest('invalid message ID')
        fixtures=self.normalize(text)
        if not await self.controls.permit('user',a): raise InvalidRequest('test rate limit')
        await self.open_account(uid)
        # PG outbox is written atomically with hold so Redis outage cannot orphan a task.
        return await self.store.submit(a,f'tg-{message_id}',fixtures)
    async def report(self,uid,batch): return await self.store.report(self._account(uid),batch)
    async def history(self,uid,page=0): return await self.store.history(self._account(uid),page=page)
    async def sweep(self): raise RuntimeError('separate fixture worker required')
    async def worker_loop(self): raise RuntimeError('separate fixture worker required')
