"""Crypto Pay API adapter (crypto-denominated invoices only)."""
import hashlib
import hmac
import re
from .base import (HTTPProvider, InvoiceResult, InvoiceSnapshot, PaymentStatus,
                   PaymentError, money, optional_money, currency, order_id,
                   safe_url, parse_json, expiry)

ASSETS = frozenset(('USDT','TON','BTC','ETH','LTC','BNB','TRX','USDC','JET'))
BASES = {'mainnet':'https://pay.crypt.bot/api/', 'testnet':'https://testnet-pay.crypt.bot/api/'}
STATUS = {'active':PaymentStatus.PENDING,'paid':PaymentStatus.PAID,'expired':PaymentStatus.EXPIRED}


def crypto_id(value):
    if isinstance(value, bool) or not isinstance(value, (int,str)):
        raise PaymentError('invalid_invoice_id')
    text = str(value)
    if not re.fullmatch(r'[1-9][0-9]{0,18}', text):
        raise PaymentError('invalid_invoice_id')
    return text


def normalize(data):
    try:
        state = data['status']
        status = STATUS[state]
        asset = currency(data['asset'])
        if data.get('currency_type','crypto') != 'crypto':
            raise PaymentError('unsupported_currency_type')
        amount = money(data['amount'])
        # Crypto-denominated paid invoices are for the face amount by contract.
        # If paid_amount/paid_asset are present, validate them instead.
        paid = (money(data.get('paid_amount') or data['amount'])
                if status is PaymentStatus.PAID else None)
        paid_asset = currency(data.get('paid_asset') or asset) if paid is not None else None
        fee = optional_money(data.get('fee_amount'))
        fee_asset = currency(data['fee_asset']) if data.get('fee_asset') and fee is not None else None
        return InvoiceSnapshot(crypto_id(data['invoice_id']),order_id(data['payload']),
            amount,asset,status,paid,paid_asset,fee,fee_asset,status is not PaymentStatus.PENDING,
            state,expected_paid_amount=amount)
    except (KeyError,TypeError):
        raise PaymentError('invalid_provider_invoice') from None


class CryptoBotProvider(HTTPProvider):
    name = 'cryptobot'

    def __init__(self, token, *, webhook_secret=None, asset='USDT', expires_in=3600,
                 allow_comments=False, allow_anonymous=False, network='mainnet', client=None):
        if not isinstance(token,str) or not token.strip():
            raise PaymentError('CRYPTOBOT_API_TOKEN_required')
        # Official signature derives from the app API token; no separate secret.
        if webhook_secret and not hmac.compare_digest(token,webhook_secret):
            raise PaymentError('CRYPTOBOT_WEBHOOK_SECRET_must_match_app_token')
        if asset not in ASSETS or network not in BASES or (asset=='JET' and network!='testnet'):
            raise PaymentError('invalid_cryptobot_configuration')
        if type(expires_in) is not int or not 1<=expires_in<=2678400:
            raise PaymentError('invalid_expiry')
        super().__init__(client)
        self._token = token
        self.scope = hashlib.sha256((network+"\0"+token).encode()).hexdigest()
        self._signature_key = hashlib.sha256(token.encode()).digest()
        self.base = BASES[network]
        self.environment = network
        self.asset, self.expires_in = asset, expires_in
        self.allow_comments, self.allow_anonymous = bool(allow_comments), bool(allow_anonymous)

    async def _call(self, method, endpoint, **kwargs):
        data = await self.request(method,self.base+endpoint,
                                  headers={'Crypto-Pay-API-Token':self._token},**kwargs)
        if data.get('ok') is not True or 'result' not in data:
            raise PaymentError('cryptobot_api_error')
        return data['result']

    async def create_invoice(self,user_id,amount,currency,order_id,**kwargs):
        from .base import order_id as valid_order
        order = valid_order(order_id)
        amount = money(amount)
        if currency != self.asset:
            raise PaymentError('unsupported_asset')
        if kwargs:
            raise PaymentError('unsupported_invoice_option')
        data = await self._call('POST','createInvoice',json={
            'currency_type':'crypto','asset':self.asset,'amount':format(amount,'f'),
            'description':'Payment invoice','payload':order,'expires_in':self.expires_in,
            'allow_comments':self.allow_comments,'allow_anonymous':self.allow_anonymous})
        if not isinstance(data,dict):
            raise PaymentError('invalid_provider_invoice')
        snap = normalize(data)
        if snap.order_id!=order or snap.amount!=amount or snap.currency!=currency:
            raise PaymentError('provider_invoice_mismatch')
        return InvoiceResult(snap.invoice_id,safe_url(data.get('bot_invoice_url') or data.get('pay_url'),
            {'t.me','pay.crypt.bot','testnet-pay.crypt.bot'}),expiry(data.get('expiration_date')),snap.status,data)

    async def get_invoice_details(self,invoice_id):
        iid = crypto_id(invoice_id)
        data = await self._call('GET','getInvoices',params={'invoice_ids':iid})
        items = data.get('items') if isinstance(data,dict) else data
        if not isinstance(items,list) or len(items)!=1 or not isinstance(items[0],dict):
            raise PaymentError('invoice_not_found')
        snap = normalize(items[0])
        if snap.invoice_id!=iid:
            raise PaymentError('provider_invoice_mismatch')
        return snap

    async def verify_webhook(self,raw_body,headers):
        sign = next((v for k,v in headers.items() if k.lower()=='crypto-pay-api-signature'),None)
        if not isinstance(sign,str) or not re.fullmatch('[0-9a-fA-F]{64}',sign):
            return False
        return hmac.compare_digest(hmac.new(self._signature_key,raw_body,hashlib.sha256).hexdigest(),sign.lower())

    def webhook_reference(self,raw_body):
        data = parse_json(raw_body)
        if data.get('update_type')!='invoice_paid':
            return None  # official API currently only publishes invoice_paid
        payload = data.get('payload')
        if not isinstance(payload,dict) or payload.get('status')!='paid':
            raise PaymentError('invalid_webhook_payload')
        return crypto_id(payload.get('invoice_id')),order_id(payload.get('payload'))

    async def healthcheck(self):
        try:
            result = await self._call('GET','getMe')
            return isinstance(result,dict)
        except PaymentError:
            return False
