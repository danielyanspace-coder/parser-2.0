"""Heleket Payment API: exact wire-body signing and verified callbacks."""
import base64
import hashlib
import hmac
import json
import re
import uuid
from .base import (HTTPProvider, InvoiceResult, InvoiceSnapshot, PaymentStatus,
                   PaymentError, money, optional_money, currency, order_id,
                   safe_url, parse_json, expiry)

HOSTS = {'https://api.heleket.com','https://api.heleket.hk'}
STATUSES = {
    **dict.fromkeys(('check','process','processing','waiting','confirm_check'),PaymentStatus.PENDING),
    **dict.fromkeys(('paid','paid_over'),PaymentStatus.PAID),
    **dict.fromkeys(('wrong_amount_waiting','wrong_amount','underpaid'),PaymentStatus.UNDERPAID),
    **dict.fromkeys(('fail','failed','system_fail','locked','cancel','canceled'),PaymentStatus.FAILED),
    'expired':PaymentStatus.EXPIRED,
    **dict.fromkeys(('refund_process','refund_paid','refund_fail'),PaymentStatus.FAILED),
}


def php_json(obj):
    # Same compact UTF-8 bytes for outgoing request and signature; PHP default
    # json_encode escapes forward slashes. Webhook uses JSON_UNESCAPED_UNICODE.
    return json.dumps(obj,ensure_ascii=False,separators=(',',':'),allow_nan=False).replace('/','\\/').encode('utf-8')


def signature(body,key):
    return hashlib.md5(base64.b64encode(body)+key.encode()).hexdigest()


def uuid_id(value):
    try:
        if not isinstance(value,str):
            raise ValueError()
        return str(uuid.UUID(value))
    except (ValueError,TypeError,AttributeError):
        raise PaymentError('invalid_invoice_id') from None


def normalize(data):
    try:
        state = data.get('payment_status') or data['status']
        status = STATUSES[state]
        nominal = currency(data['currency'])
        payer = currency(data['payer_currency']) if data.get('payer_currency') else None
        final = data['is_final']
        if type(final) is not bool:
            raise PaymentError('invalid_provider_invoice')
        paid = optional_money(data.get('payment_amount'))
        expected = optional_money(data.get('payer_amount'))
        fee = optional_money(data.get('commission'))
        if status is PaymentStatus.PAID and not final:
            status = PaymentStatus.PENDING
        return InvoiceSnapshot(uuid_id(data['uuid']),order_id(data['order_id']),money(data['amount']),
            nominal,status,paid,payer,fee,payer if fee is not None else None,final,state,
            expected_paid_amount=expected,refund_status=state if state.startswith('refund_') else None)
    except (KeyError,TypeError):
        raise PaymentError('invalid_provider_invoice') from None


class HeleketProvider(HTTPProvider):
    name = 'heleket'

    def __init__(self,merchant_uuid,api_key,*,webhook_secret=None,callback_url,
                 lifetime=3600,network=None,is_payment_multiple=False,base='https://api.heleket.hk',client=None):
        if not merchant_uuid or not api_key:
            raise PaymentError('HELEKET_MERCHANT_UUID_and_HELEKET_API_KEY_required')
        if webhook_secret and not hmac.compare_digest(api_key,webhook_secret):
            raise PaymentError('HELEKET_WEBHOOK_SECRET_must_match_payment_key')
        merchant = uuid_id(merchant_uuid)
        if base not in HOSTS or type(lifetime) is not int or not 300<=lifetime<=43200:
            raise PaymentError('invalid_heleket_configuration')
        if network and not re.fullmatch('[a-z0-9_-]{1,20}',network):
            raise PaymentError('invalid_network')
        callback=safe_url(callback_url)
        if len(callback)>150:
            raise PaymentError('invalid_callback_url')
        super().__init__(client)
        self._key,self._merchant = api_key,merchant
        self.scope = hashlib.sha256((merchant+"\0"+api_key).encode()).hexdigest()
        self.base,self.callback_url = base,callback
        self.environment = "merchant"
        self.network,self.lifetime,self.multiple = network,lifetime,bool(is_payment_multiple)

    async def _call(self,endpoint,data):
        body=php_json(data)
        result=await self.request('POST',self.base+'/v1/payment'+endpoint,
            headers={'merchant':self._merchant,'sign':signature(body,self._key),'Content-Type':'application/json'},content=body)
        if type(result.get('state')) is not int or result['state']!=0 or 'result' not in result:
            raise PaymentError('heleket_api_error')
        return result['result']

    async def create_invoice(self,user_id,amount,currency,order_id,**kwargs):
        from .base import order_id as valid_order, currency as valid_currency
        order=valid_order(order_id)
        amount=money(amount); asset=valid_currency(currency)
        if kwargs: raise PaymentError('unsupported_invoice_option')
        body={'amount':format(amount,'f'),'currency':asset,'order_id':order,'url_callback':self.callback_url,
              'lifetime':self.lifetime,'is_payment_multiple':self.multiple}
        if self.network: body['network']=self.network
        data=await self._call('',body)
        if not isinstance(data,dict): raise PaymentError('invalid_provider_invoice')
        snap=normalize(data)
        if snap.order_id!=order or snap.amount!=amount or snap.currency!=asset:
            raise PaymentError('provider_invoice_mismatch')
        return InvoiceResult(snap.invoice_id,safe_url(data.get('url'),{'pay.heleket.hk','pay.heleket.com'}),
                             expiry(data.get('expired_at')),snap.status,data,data.get('address'))

    async def get_invoice_details(self,invoice_id):
        try: data={'uuid':uuid_id(invoice_id)}
        except PaymentError: data={'order_id':order_id(invoice_id)}
        result=await self._call('/info',data)
        if not isinstance(result,dict): raise PaymentError('invalid_provider_invoice')
        snap=normalize(result)
        if ('uuid' in data and snap.invoice_id!=data['uuid']) or ('order_id' in data and snap.order_id!=data['order_id']):
            raise PaymentError('provider_invoice_mismatch')
        return snap

    async def verify_webhook(self,raw_body,headers):
        try:
            data=parse_json(raw_body)
            sign=data.pop('sign',None)
            if not isinstance(sign,str) or not re.fullmatch('[0-9a-fA-F]{32}',sign): return False
            return hmac.compare_digest(signature(php_json(data),self._key),sign.lower())
        except (PaymentError,ValueError,UnicodeError,TypeError,RecursionError):
            return False

    def webhook_reference(self,raw_body):
        data=parse_json(raw_body)
        if data.get('type')!='payment': return None
        return uuid_id(data.get('uuid')),order_id(data.get('order_id'))

    async def healthcheck(self):
        try: return isinstance(await self._call('/services',{}),list)
        except PaymentError: return False
