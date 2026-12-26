import json,hashlib
from redis.asyncio import Redis

class Controls:
    def __init__(self,redis:Redis,prefix='checker-fixtures'):
        self.redis=redis; self.prefix=prefix
    async def cached_settings(self,store):
        key=self.prefix+':settings'; generation=key+':generation'
        try:
            old=await self.redis.get(key)
            if old is not None: return json.loads(old)
            version=await self.redis.get(generation) or '0'
        except Exception:
            return await store.settings()
        data=await store.settings()
        try:
            await self.redis.eval("if (redis.call('GET',KEYS[2]) or '0')==ARGV[1] then redis.call('SET',KEYS[1],ARGV[2],'EX',2) end",2,key,generation,version,json.dumps(data))
        except Exception: pass
        return data
    async def invalidate(self):
        key=self.prefix+':settings'
        try:
            await self.redis.eval("redis.call('INCR',KEYS[2]); redis.call('DEL',KEYS[1]); return 1",2,key,key+':generation')
        except Exception:
            # PostgreSQL is authoritative, the local TTL bounds stale reads.
            pass
    async def change(self,store,**kwargs):
        result=await store.settings(**kwargs); await self.invalidate(); return result
    async def permit(self,scope,identity,limit=10,seconds=60):
        if scope not in ('user','ip') or not 1<=limit<=100 or not 1<=seconds<=3600: raise ValueError('invalid test limit')
        key=f'{self.prefix}:limit:{scope}:'+hashlib.sha256(str(identity).encode()).hexdigest()
        count=await self.redis.eval("local n=redis.call('INCR',KEYS[1]); if n==1 then redis.call('EXPIRE',KEYS[1],ARGV[1]); end; return n",1,key,seconds)
        return count<=limit
