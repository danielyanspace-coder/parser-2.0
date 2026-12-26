"""Transactional external-payment receipt journal. Never writes QA accounts/ledger."""
import asyncio
import hashlib
import hmac
from datetime import datetime, timezone
from decimal import Decimal
from .base import (PaymentStatus,PaymentError,InvoiceResult,money,currency,order_id)
from ..db import execute,one,rows,now

DAY=86400000
# A normal pending invoice is polled every minute; terminal invoices daily.
PENDING_INTERVAL=60000
TERMINAL_INTERVAL=DAY


class PaymentService:
    def __init__(self,store,providers,identity_key,*,asset='USDT',
                 min_amount=Decimal('1'),max_amount=Decimal('1000'),alert=None):
        if not isinstance(identity_key,bytes) or len(identity_key)<32:
            raise PaymentError('PAYMENT_IDENTITY_KEY_required_min_32_bytes')
        self.store,self.providers,self.identity_key=store,dict(providers),identity_key
        self.asset=currency(asset)
        self.min_amount,self.max_amount=money(min_amount),money(max_amount)
        if self.min_amount>self.max_amount: raise PaymentError('invalid_payment_limits')
        self.alert=alert

    def provider(self,name):
        if name not in self.providers: raise PaymentError('payment_provider_disabled')
        return self.providers[name]

    def _identity(self,user_id):
        if type(user_id) is not int or not 1<=user_id<2**63: raise PaymentError('invalid_customer')
        return hmac.new(self.identity_key,str(user_id).encode(),hashlib.sha256).hexdigest()

    async def close(self):
        for provider in self.providers.values(): await provider.close()

    async def create_invoice(self,provider,user_id,amount,currency_code,order):
        """For an authorized, separate merchant product, NOT the fixture Telegram bot.
        Caller supplies a trusted authenticated user and unique order id.
        """
        p=self.provider(provider)
        owner=self._identity(user_id); order=order_id(order); amount=money(amount)
        if currency_code!=self.asset or not self.min_amount<=amount<=self.max_amount:
            raise PaymentError('amount_or_currency_outside_payment_policy')
        t=now()
        async with self.store.engine.begin() as c:
            inserted=await one(c,"""INSERT INTO payment_invoices(order_id,customer_ref,provider,provider_scope,environment,currency,amount,status,created,updated,next_check)
                VALUES(:o,:u,:p,:scope,:env,:cur,:a,'creating',:t,:t,:next)
                ON CONFLICT(order_id) DO NOTHING RETURNING order_id""",o=order,u=owner,p=provider,scope=p.scope,env=p.environment,cur=currency_code,a=amount,t=t,next=t+120000)
            if not inserted:
                old=await one(c,'SELECT * FROM payment_invoices WHERE order_id=:o FOR UPDATE',o=order)
                if (old['provider'],old['provider_scope'],old['customer_ref'],old['currency'],old['amount'])!=(provider,p.scope,owner,currency_code,amount):
                    raise PaymentError('order_conflict')
                # Never retry an ambiguous create: Crypto Pay has no create idempotency key.
                if not old['invoice_id'] or old['status'] in ('creating','creation_unknown','review'):
                    raise PaymentError('invoice_creation_requires_review')
                return InvoiceResult(old['invoice_id'],old['pay_url'],datetime.fromtimestamp(old['expires_at']/1000,timezone.utc),
                                     PaymentStatus(old['status']),{})
        try:
            result=await p.create_invoice(user_id,amount,currency_code,order)
            if result.status is not PaymentStatus.PENDING:
                raise PaymentError('unexpected_initial_status')
            if result.expires_at<=datetime.now(timezone.utc):
                raise PaymentError('invoice_already_expired')
            async with self.store.engine.begin() as c:
                changed=await execute(c,"""UPDATE payment_invoices SET invoice_id=:id,pay_url=:url,expires_at=:exp,
                    status='pending',updated=:t,next_check=:t WHERE order_id=:o AND status='creating'""",
                    id=result.invoice_id,url=result.pay_url,exp=int(result.expires_at.timestamp()*1000),t=now(),o=order)
                if changed.rowcount!=1: raise PaymentError("invoice_creation_requires_review")
            return result
        except Exception:
            # Even timeout after provider accepted invoice is ambiguous, not retryable.
            async with self.store.engine.begin() as c:
                await execute(c,"""UPDATE payment_invoices SET status='creation_unknown',review=true,
                    review_reason='creation_unknown',updated=:t WHERE order_id=:o AND status='creating'""",t=now(),o=order)
            raise PaymentError('invoice_creation_requires_review') from None

    async def _review(self,c,order,reason,stamp,provider_status=None,refund=None):
        await execute(c,"""UPDATE payment_invoices SET review=true,review_reason=:reason,
             status=CASE WHEN status='paid' THEN status ELSE 'review' END,
             provider_status=COALESCE(:ps,provider_status),refund_status=COALESCE(:refund,refund_status),
             updated=:t,last_observed=:obs,next_check=:next WHERE order_id=:o""",
             o=order,reason=reason,t=now(),obs=stamp,next=now()+TERMINAL_INTERVAL,ps=provider_status,refund=refund)
        return 'review'

    async def apply_snapshot(self,provider,order,snapshot,stamp):
        """Serialize paid status + receipt in one transaction. No credit from callback payload."""
        async with self.store.engine.begin() as c:
            row=await one(c,'SELECT * FROM payment_invoices WHERE order_id=:o AND provider=:p FOR UPDATE',o=order,p=provider)
            if not row or row['provider_scope']!=self.provider(provider).scope: return 'unknown'
            if stamp<row['last_observed']: return 'stale'
            if not row['invoice_id']: return 'not_ready'
            if (snapshot.invoice_id,snapshot.order_id,snapshot.currency,snapshot.amount)!=(row['invoice_id'],order,row['currency'],row['amount']):
                return await self._review(c,order,'invoice_identity_or_amount',stamp)
            previous=await one(c,'SELECT * FROM payment_ledger WHERE order_id=:o',o=order)
            if snapshot.refund_status:
                return await self._review(c,order,'refund_reported',stamp,snapshot.provider_status,snapshot.refund_status)
            if snapshot.status is PaymentStatus.PAID:
                # The monetary journal supports same-currency exact-face settlement.
                # No automatic FX, discounted payment, partial credit or excess credit.
                if (not snapshot.final or snapshot.paid_currency!=row['currency'] or snapshot.paid_amount is None
                    or snapshot.paid_amount<row['amount'] or
                    (snapshot.expected_paid_amount is not None and snapshot.paid_amount<snapshot.expected_paid_amount)):
                    return await self._review(c,order,'unverified_paid_amount',stamp,snapshot.provider_status)
                if not previous and (row['status'] in ('expired','failed','creation_unknown','review') or row['review']):
                    return await self._review(c,order,'terminal_or_review_payment',stamp,snapshot.provider_status)
                fee=snapshot.fee_amount if snapshot.fee_currency is not None else None
                fee_currency=snapshot.fee_currency if fee is not None else None
                if previous:
                    if row['status']!='paid':
                        return await self._review(c,order,'receipt_status_mismatch',stamp,snapshot.provider_status)
                    if (previous['currency'],previous['amount'],previous['paid_amount'])!=(row['currency'],row['amount'],snapshot.paid_amount):
                        return await self._review(c,order,'receipt_mismatch',stamp,snapshot.provider_status)
                    # Preserve original receipt; missing fee information is not zero.
                    if fee is not None and previous['fee_amount'] is not None and (fee,fee_currency)!=(previous['fee_amount'],previous['fee_currency']):
                        return await self._review(c,order,'fee_mismatch',stamp,snapshot.provider_status)
                elif row['status']=='paid':
                    return await self._review(c,order,'missing_receipt',stamp,snapshot.provider_status)
                else:
                    await execute(c,"""INSERT INTO payment_ledger(order_id,kind,amount,currency,paid_amount,fee_amount,fee_currency,created)
                        VALUES(:o,'deposit',:a,:cur,:paid,:fee,:fc,:t)""",o=order,a=row['amount'],cur=row['currency'],
                        paid=snapshot.paid_amount,fee=fee,fc=fee_currency,t=now())
                over=snapshot.paid_amount>row['amount']
                # Repeated successful callbacks preserve any unresolved review/refund flag.
                review=over or row['review']; reason=row['review_reason'] or ('overpaid' if over else None)
                await execute(c,"""UPDATE payment_invoices SET status='paid',provider_status=:ps,
                    review=:review,review_reason=:reason,last_error=NULL,error_count=0,updated=:t,last_observed=:obs,next_check=:next
                    WHERE order_id=:o""",ps=snapshot.provider_status,review=review,reason=reason,t=now(),
                    obs=stamp,next=now()+TERMINAL_INTERVAL,o=order)
                return 'paid' if not previous else 'duplicate'
            if previous or row['status']=='paid':
                return await self._review(c,order,'provider_not_paid',stamp,snapshot.provider_status)
            if row['review'] or row['status']=='review': return 'review'
            # No regression from a known terminal status on an old/non-final response.
            status=snapshot.status.value
            if row['status'] in ('expired','failed'):
                status=row['status']
            final_underpayment=status=='underpaid' and snapshot.final
            interval=TERMINAL_INTERVAL if status in ('expired','failed') or final_underpayment else PENDING_INTERVAL
            await execute(c,"""UPDATE payment_invoices SET status=:s,provider_status=:ps,last_error=NULL,error_count=0,
                 review=:review,review_reason=:reason,updated=:t,last_observed=:obs,next_check=:next WHERE order_id=:o""",s=status,ps=snapshot.provider_status,review=final_underpayment,reason='final_underpayment' if final_underpayment else None,
                 t=now(),obs=stamp,next=now()+interval,o=order)
            return 'review' if final_underpayment else status

    async def notify_review(self):
        if self.alert:
            try: await self.alert()
            except Exception: pass

    async def refresh(self,provider,invoice_id,order):
        """Check registered identity before remote request; authenticated GET/INFO is authority."""
        p=self.provider(provider)
        async with self.store.engine.connect() as c:
            row=await one(c,'SELECT invoice_id,provider_scope FROM payment_invoices WHERE provider=:p AND order_id=:o',p=provider,o=order)
        if not row or row['provider_scope']!=p.scope: return 'unknown'
        if row['invoice_id'] is None: return 'not_ready'
        if row['invoice_id']!=invoice_id: return 'unknown'
        stamp=now()
        snap=await p.get_invoice_details(invoice_id)
        result=await self.apply_snapshot(provider,order,snap,stamp)
        if result=='review': await self.notify_review()
        return result

    async def reconcile(self,limit=20):
        if type(limit) is not int or not 1<=limit<=50: raise PaymentError('invalid_reconcile_limit')
        result={'checked':0,'review':0,'errors':0,'paid':0,'unresolved':0}
        if not self.providers: return result
        t=now()
        async with self.store.engine.begin() as c:
            # An interrupted non-idempotent create remains visible for human review.
            await execute(c,"""UPDATE payment_invoices SET status='creation_unknown',review=true,review_reason='creation_unknown'
                WHERE status='creating' AND next_check<=:t""",t=t)
            # Changed merchant credentials or mainnet/testnet mismatches must not poll another merchant's IDs.
            items=await rows(c,"""SELECT order_id,provider,invoice_id,error_count FROM payment_invoices
                WHERE invoice_id IS NOT NULL AND provider=ANY(:providers) AND provider_scope=ANY(:scopes) AND next_check<=:t
                ORDER BY next_check,order_id LIMIT :lim FOR UPDATE SKIP LOCKED""",providers=list(self.providers),scopes=[p.scope for p in self.providers.values()],t=t,lim=limit)
            for item in items:
                await execute(c,'UPDATE payment_invoices SET next_check=:next WHERE order_id=:o',next=t+300000,o=item['order_id'])
        for item in items:
            try:
                status=await self.refresh(item['provider'],item['invoice_id'],item['order_id'])
                result['checked']+=1
                if status in ('review','paid'): result[status]+=1
            except PaymentError:
                result['errors']+=1
                async with self.store.engine.begin() as c:
                    await execute(c,"""UPDATE payment_invoices SET error_count=error_count+1,last_error='lookup_failed',
                        next_check=:next WHERE order_id=:o AND next_check<=:leased""",
                        next=now()+min(3600000,60000*2**min(item['error_count'],6)),o=item['order_id'],leased=t+300000)
        # Alert on orders that need intervention even when no new callback arrives.
        async with self.store.engine.connect() as c:
            unresolved=await one(c,"SELECT count(*) n FROM payment_invoices WHERE review OR error_count>0 OR provider_scope<>ALL(:scopes)",scopes=[p.scope for p in self.providers.values()])
        result['unresolved']=unresolved['n']
        if result['errors'] or result['review'] or result['unresolved']: await self.notify_review()
        return result

    async def run(self,stop):
        while not stop.is_set():
            try: await self.reconcile()
            except Exception:
                # No provider response or secrets in logs; retry next tick.
                import logging
                logging.getLogger('fixture-monitor').warning('External payment reconciliation unavailable')
            try: await asyncio.wait_for(stop.wait(),30)
            except TimeoutError: pass
