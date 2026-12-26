"""Closed mock HTTP source. MockTransport never opens a network connection.
No external provider protocol, checkout URLs, currency or payment credentials.
"""
import hashlib,hmac,json,re,uuid
import httpx

AMOUNTS=(20,40,100)
STATES=frozenset(('waiting','partial','expired','complete'))

class LabKeyMissing(ValueError): pass
class BadLabSignature(ValueError): pass

class FixtureSource:
    def __init__(self,key: bytes):
        if not isinstance(key,bytes) or len(key)<32: raise LabKeyMissing('A local ephemeral lab key (32 bytes) is required; no payment API key is used.')
        self.key=key; self.records={}
        self.client=httpx.AsyncClient(transport=httpx.MockTransport(self._mock),base_url='https://invoice-lab.invalid')
    async def close(self): await self.client.aclose()
    def _mock(self,request):
        if request.url.host!='invoice-lab.invalid': return httpx.Response(400)
        if request.method=='POST' and request.url.path=='/fixture':
            v=json.loads(request.content)
            if set(v)!= {'id','units'} or not re.fullmatch(r'sim-[0-9a-f]{32}',v['id']) or v['units'] not in AMOUNTS: return httpx.Response(400)
            old=self.records.get(v['id'])
            if old and old['units']!=v['units']: return httpx.Response(409)
            if not old: self.records[v['id']]={'units':v['units'],'state':'waiting','received':0}
            return httpx.Response(201,json={'fixture_id':v['id'],'mode':'simulation-only'})
        if request.method=='GET' and request.url.path.startswith('/fixture/'):
            record=self.records.get(request.url.path.rsplit('/',1)[1]); return httpx.Response(200,json=record) if record else httpx.Response(404)
        return httpx.Response(404)
    async def create(self,invoice,units):
        response=await self.client.post('/fixture',json={'id':invoice,'units':units}); response.raise_for_status(); return response.json()
    async def poll(self,invoice):
        response=await self.client.get('/fixture/'+invoice)
        if response.status_code==404: return None
        response.raise_for_status(); return response.json()
    def simulate(self,invoice,state,received):
        if state not in STATES or type(received) is not int or not 0<=received<=100: raise ValueError('invalid fixture scenario')
        self.records[invoice].update(state=state,received=received)
        return self.event(invoice)
    def event(self,invoice):
        r=self.records[invoice]
        # Local test message, deliberately unrelated to third-party signatures.
        body=json.dumps({'event':uuid.uuid4().hex,'invoice':invoice,'state':r['state'],'units':r['received']},sort_keys=True,separators=(',',':')).encode()
        return body,self.sign(body)
    def sign(self,body): return hmac.new(self.key,b'fixture-lab-v1\x00'+body,hashlib.sha256).hexdigest()
    def validate(self,body,signature):
        if not isinstance(body,bytes) or len(body)>512 or not isinstance(signature,str) or not re.fullmatch(r'[0-9a-f]{64}',signature) or not hmac.compare_digest(self.sign(body),signature):
            raise BadLabSignature('invalid local fixture signature')
        try: d=json.loads(body)
        except (ValueError,UnicodeDecodeError): raise ValueError('invalid fixture event') from None
        if not isinstance(d,dict) or set(d)!= {'event','invoice','state','units'} or not isinstance(d['event'],str) or not re.fullmatch(r'[0-9a-f]{32}',d['event']) or not isinstance(d['invoice'],str) or not re.fullmatch(r'sim-[0-9a-f]{32}',d['invoice']) or not isinstance(d['state'],str) or d['state'] not in STATES or type(d['units']) is not int or not 0<=d['units']<=100: raise ValueError('invalid fixture event')
        return d
