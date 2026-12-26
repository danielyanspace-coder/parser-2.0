"""Opt-in merchant adapters. No keys required for the existing QA application."""
import os
from .base import PaymentError
from .cryptobot import CryptoBotProvider
from .heleket import HeleketProvider
from .service import PaymentService


def selection(env):
    value=env.get('PAYMENT_PROVIDER','disabled').strip().lower()
    if value in ('','disabled'): return ()
    if value=='both': return ('cryptobot','heleket')
    if value in ('cryptobot','heleket'): return (value,)
    raise PaymentError('invalid_PAYMENT_PROVIDER')


def boolean(env,key,default='0'):
    raw=env.get(key,default)
    if raw not in ('0','1'): raise PaymentError('invalid_payment_boolean')
    return raw=='1'


async def build_service(store,env=None,*,alert=None,clients=None):
    env=os.environ if env is None else env
    providers={}; clients=clients or {}
    selected=selection(env)
    if not selected: return None
    # Deliberately separate enablement for an authorized external merchant deployment.
    # This never enables buying Checker fixtures/test credits.
    if env.get('PAYMENT_EXTERNAL_ENABLED','0')!='1':
        raise PaymentError('PAYMENT_EXTERNAL_ENABLED_required')
    try:
        for name in selected:
            if name=='cryptobot':
                providers[name]=CryptoBotProvider(env.get('CRYPTOBOT_API_TOKEN',''),
                    webhook_secret=env.get('CRYPTOBOT_WEBHOOK_SECRET') or None,
                    asset=env.get('PAYMENT_CURRENCY','USDT'),expires_in=int(env.get('CRYPTOBOT_EXPIRES_IN','3600')),
                    allow_comments=boolean(env,'CRYPTOBOT_ALLOW_COMMENTS'),allow_anonymous=boolean(env,'CRYPTOBOT_ALLOW_ANONYMOUS'),
                    network=env.get('CRYPTOBOT_NETWORK','mainnet'),client=clients.get(name))
            else:
                providers[name]=HeleketProvider(env.get('HELEKET_MERCHANT_UUID',''),env.get('HELEKET_API_KEY',''),
                    webhook_secret=env.get('HELEKET_WEBHOOK_SECRET') or None,callback_url=env.get('HELEKET_CALLBACK_URL',''),
                    lifetime=int(env.get('HELEKET_LIFETIME','3600')),network=env.get('HELEKET_NETWORK') or None,
                    is_payment_multiple=boolean(env,'HELEKET_IS_PAYMENT_MULTIPLE'),base=env.get('HELEKET_API_BASE','https://api.heleket.hk'),
                    client=clients.get(name))
        return PaymentService(store,providers,env.get('PAYMENT_IDENTITY_KEY','').encode(),
            asset=env.get('PAYMENT_CURRENCY','USDT'),min_amount=env.get('PAYMENT_MIN_AMOUNT','1'),
            max_amount=env.get('PAYMENT_MAX_AMOUNT','1000'),alert=alert)
    except Exception as exc:
        for provider in providers.values(): await provider.close()
        if isinstance(exc,PaymentError): raise
        raise PaymentError('invalid_payment_configuration') from None
