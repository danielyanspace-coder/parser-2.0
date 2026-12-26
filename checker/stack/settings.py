import json,hashlib
from redis.asyncio import Redis

class Controls:
    def __init__(self,redis:Redis,prefix='checker-fixtures'):
        self.redis=redis; self.prefix=prefix
    async def cached_settings(self,store):
        key=self.prefix+':settings'; old=await self.redis.get(key)
        if old is not None: return json.loads(old)
        data=await store.settings(); await self.redis.set(key,json.dumps(data),ex=2); return data
    async def change(self,store,**kwargs):
        result=await store.settings(**kwargs); await self.redis.delete(self.prefix+':settings'); return result
    async def permit(self,scope,identity,limit=10,seconds=60):
        if scope not in ('user','ip') or not 1<=limit<=100 or not 1<=seconds<=3600: raise ValueError('invalid test limit')
        key=f'{self.prefix}:limit:{scope}:'+hashlib.sha256(str(identity).encode()).hexdigest()
        count=await self.redis.eval("local n=redis.call('INCR',KEYS[1]); if n==1 then redis.call('EXPIRE',KEYS[1],ARGV[1]); end; return n",1,key,seconds)
        return count<=limit
