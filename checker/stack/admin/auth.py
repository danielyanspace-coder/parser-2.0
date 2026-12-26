"""Fail-closed private dashboard auth. No credentials in the repository."""
import asyncio,base64,hashlib,hmac,json,os,re,secrets,time,struct
from dataclasses import dataclass
from fastapi import HTTPException,Request
from ..settings import Controls
from ..db import execute,now
from ..privacy import audit_peer,clean_reason

COOKIE='fixture_admin_session'
ROLES={'viewer':0,'admin':1,'superadmin':2}
def derive(password,salt):
    return hashlib.scrypt(password.encode(),salt=salt,n=32768,r=8,p=3,maxmem=64*1024*1024,dklen=32)
def password_hash(password):
    salt=secrets.token_bytes(16); return '$scrypt$32768$8$3$'+salt.hex()+'$'+derive(password,salt).hex()
def valid_hash(value): return bool(re.fullmatch(r'\$scrypt\$32768\$8\$3\$[0-9a-f]{32}\$[0-9a-f]{64}',value))
def verify_password(encoded,password):
    if not valid_hash(encoded): return False
    salt,expected=encoded.split('$')[-2:]; return hmac.compare_digest(derive(password,bytes.fromhex(salt)),bytes.fromhex(expected))
def totp_code(secret,step,digits=6):
    key=base64.b32decode(secret+'='*((-len(secret))%8),casefold=False)
    mac=hmac.new(key,struct.pack('>Q',step),hashlib.sha1).digest(); offset=mac[-1]&15
    return str((int.from_bytes(mac[offset:offset+4],'big')&0x7fffffff)%(10**digits)).zfill(digits)

TTL=3600

@dataclass(frozen=True)
class User:
    name:str
    role:str
    password_hash:str
    totp_secret:str

@dataclass(frozen=True)
class AdminConfig:
    users:dict[str,User]
    origin:str
    secure:bool=True
    @classmethod
    def from_env(cls):
        raw=os.getenv('CHECKER_ADMIN_USERS_JSON','')
        if not raw: return None
        data=json.loads(raw); origin=os.environ['CHECKER_ADMIN_ORIGIN'].rstrip('/')
        if not re.fullmatch(r'https?://[A-Za-z0-9.\-]+(?::[0-9]+)?',origin): raise ValueError('invalid admin origin')
        secure=os.getenv('CHECKER_ADMIN_INSECURE_LOCAL')!='1'
        if not secure and not re.fullmatch(r'http://(?:localhost|127\.0\.0\.1)(?::[0-9]+)?',origin): raise ValueError('insecure cookies permitted only on loopback')
        if not isinstance(data,list) or not 1<=len(data)<=10: raise ValueError('invalid private admin users')
        users={}
        for item in data:
            u=User(**item)
            if not re.fullmatch(r'[a-z0-9_-]{1,32}',u.name) or u.role not in ROLES or u.name in users or not valid_hash(u.password_hash) or not re.fullmatch(r'(?:[A-Z2-7]{32}|[A-Z2-7]{64})',u.totp_secret): raise ValueError('invalid private admin account')
            users[u.name]=u
        return cls(users,origin,secure)

def ip(request): return (request.client.host if request.client else 'unknown')[:64]
def digest(value): return hashlib.sha256(value.encode()).hexdigest()

async def audit(c,actor,role,action,target,reason,peer,outcome='ok'):
    masked,ciphertext=audit_peer(peer)
    await execute(c,'INSERT INTO admin_audit(actor,role,action,target,reason,ip,ip_ciphertext,outcome,created) VALUES (:a,:r,:x,:target,:why,:ip,:enc,:o,:t)',a=actor,r=role,x=action,target=target,why=clean_reason(reason),ip=masked,enc=ciphertext,o=outcome,t=now())

class Auth:
    def __init__(self,store,redis,config):
        self.store=store; self.redis=redis; self.cfg=config; self.limits=Controls(redis,'fixture-admin-auth'); self.dummy=password_hash(secrets.token_hex(32))
    def key(self,token): return 'fixture-admin:session:'+digest(token)
    def origin(self,request):
        origin=request.headers.get('origin')
        if origin is not None and origin!=self.cfg.origin: raise HTTPException(403,'origin rejected')
    async def record(self,name,role,action,request,outcome):
        async with self.store.engine.begin() as c: await audit(c,name,role,action,'session','authentication',ip(request),outcome)
    async def login(self,request,name,password,code):
        self.origin(request)
        ip_ok=await self.limits.permit('ip',ip(request),limit=12,seconds=60)
        user_ok=await self.limits.permit('user',name,limit=5,seconds=60)
        u=self.cfg.users.get(name)
        if not ip_ok or not user_ok:
            await self.record(name,u.role if u else 'unknown','login',request,'rate_limited'); raise HTTPException(429,'too many login attempts')
        valid=await asyncio.to_thread(verify_password,u.password_hash if u else self.dummy,password)
        step=None
        if u and valid:
            t=int(time.time())//30
            for i in (0,-1,1):
                if hmac.compare_digest(totp_code(u.totp_secret,t+i),code): step=t+i; break
        if step is None or not await self.redis.set(f'fixture-admin:totp:{digest(name)}:{step}','1',nx=True,ex=120):
            await self.record(name,u.role if u else 'unknown','login',request,'denied'); raise HTTPException(401,'invalid credentials or code')
        token=secrets.token_urlsafe(32); session={'name':name,'role':u.role,'csrf':secrets.token_urlsafe(32)}
        await self.redis.set(self.key(token),json.dumps(session),ex=TTL)
        await self.record(name,u.role,'login',request,'ok'); return token,session
    async def session(self,request,role='viewer',write=False):
        token=request.cookies.get(COOKIE,'')
        if len(token)!=43: raise HTTPException(401,'authentication required')
        raw=await self.redis.get(self.key(token))
        if not raw: raise HTTPException(401,'authentication required')
        s=json.loads(raw); user=self.cfg.users.get(s['name'])
        if not user or user.role!=s['role']: raise HTTPException(401,'authentication required')
        if ROLES[user.role]<ROLES[role]: raise HTTPException(403,'insufficient role')
        if write:
            self.origin(request)
            if not hmac.compare_digest(request.headers.get('x-csrf-token','').encode(),s['csrf'].encode()): raise HTTPException(403,'CSRF rejected')
        return s
    async def logout(self,request,s):
        await self.redis.delete(self.key(request.cookies[COOKIE])); await self.record(s['name'],s['role'],'logout',request,'ok')
