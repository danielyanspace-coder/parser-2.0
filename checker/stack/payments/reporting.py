"""Bounded read-only financial reporting, separate from QA balances."""
from decimal import Decimal
from ..db import rows,one,now
from .base import PaymentError

STATES=('','creating','creation_unknown','pending','paid','expired','failed','underpaid','review')
PROVIDERS=('','cryptobot','heleket')

def exact(records):
    return [{k:format(v,'f') if isinstance(v,Decimal) else v for k,v in row.items()} for row in records]


async def list_invoices(store,status='',provider='',days=30,page=0,limit=50):
    if status not in STATES or provider not in PROVIDERS or not 1<=days<=3650 or not 0<=page<=1000 or not 1<=limit<=5000:
        raise PaymentError('invalid_payment_filter')
    cutoff=now()-days*86400000
    async with store.engine.connect() as c:
        records=await rows(c,"""SELECT i.order_id,i.provider,i.environment,i.invoice_id,i.currency,i.amount,
            i.status,i.provider_status,i.created,i.updated,i.expires_at,i.review,i.review_reason,
            i.refund_status,i.error_count,i.last_error,l.paid_amount,l.fee_amount,l.fee_currency,l.created AS recorded_at
            FROM payment_invoices i LEFT JOIN payment_ledger l ON l.order_id=i.order_id
            WHERE i.created>=:cutoff AND (:p='' OR i.provider=:p)
            AND (:s='' OR i.status=:s OR (:s='review' AND i.review))
            ORDER BY i.created DESC,i.order_id LIMIT :lim OFFSET :off""",
            cutoff=cutoff,p=provider,s=status,lim=limit+1,off=page*limit)
    return {'items':exact(records[:limit]),'has_next':len(records)>limit}


async def summary(store,days=30):
    if not 1<=days<=3650: raise PaymentError('invalid_payment_period')
    cutoff=now()-days*86400000
    async with store.engine.connect() as c:
        counts=await rows(c,"""SELECT provider,environment,status,count(*) AS count,
            count(*) FILTER(WHERE review) AS review,
            COALESCE(sum(error_count),0) AS pending_lookup_errors
            FROM payment_invoices WHERE created>=:t GROUP BY provider,environment,status ORDER BY provider,environment,status""",t=cutoff)
        receipts=await rows(c,"""SELECT i.provider,i.environment,l.currency,count(*) AS count,sum(l.amount) AS face_total,
            sum(l.paid_amount) AS gross_received FROM payment_ledger l JOIN payment_invoices i USING(order_id)
            WHERE l.created>=:t GROUP BY i.provider,i.environment,l.currency ORDER BY i.provider,i.environment,l.currency""",t=cutoff)
        fees=await rows(c,"""SELECT i.provider,i.environment,l.fee_currency AS currency,count(*) AS count,sum(l.fee_amount) AS fee_total
            FROM payment_ledger l JOIN payment_invoices i USING(order_id) WHERE l.created>=:t AND l.fee_amount IS NOT NULL
            GROUP BY i.provider,i.environment,l.fee_currency ORDER BY i.provider,i.environment,l.fee_currency""",t=cutoff)
        refunds=await rows(c,"""SELECT provider,environment,refund_status,count(*) AS count
            FROM payment_invoices WHERE updated>=:t AND refund_status IS NOT NULL GROUP BY provider,environment,refund_status ORDER BY provider,environment,refund_status""",t=cutoff)
        unknown=await one(c,"SELECT count(*) n FROM payment_ledger WHERE created>=:t AND fee_amount IS NULL",t=cutoff)
    return {'days':days,'counts':counts,'receipts':exact(receipts),'fees':exact(fees),'refunds':refunds,'unknown_fees':unknown['n']}


async def prometheus_counts(store):
    async with store.engine.connect() as c:
        counts=await rows(c,"SELECT provider,environment,status,count(*) n FROM payment_invoices GROUP BY provider,environment,status")
        errors=await rows(c,"SELECT provider,environment,COALESCE(sum(error_count),0) n FROM payment_invoices GROUP BY provider,environment")
        receipts=await rows(c,"SELECT i.provider,i.environment,count(*) n FROM payment_ledger l JOIN payment_invoices i USING(order_id) GROUP BY i.provider,i.environment")
        fees=await rows(c,"SELECT i.provider,i.environment,l.fee_currency currency,sum(l.fee_amount) n FROM payment_ledger l JOIN payment_invoices i USING(order_id) WHERE l.fee_amount IS NOT NULL GROUP BY i.provider,i.environment,l.fee_currency")
        missing=await rows(c,"SELECT i.provider,i.environment,count(*) n FROM payment_ledger l JOIN payment_invoices i USING(order_id) WHERE l.fee_amount IS NULL GROUP BY i.provider,i.environment")
    # Provider, status and currency are validated allowlisted/alphanumeric fields.
    result=['# TYPE checker_external_payment_invoices gauge']
    for r in counts: result.append(f'checker_external_payment_invoices{{provider="{r["provider"]}",environment="{r["environment"]}",status="{r["status"]}"}} {r["n"]}')
    result.append('# TYPE checker_external_payment_receipts gauge')
    for r in receipts: result.append(f'checker_external_payment_receipts{{provider="{r["provider"]}",environment="{r["environment"]}"}} {r["n"]}')
    result.append('# TYPE checker_external_payment_lookup_errors gauge')
    for r in errors: result.append(f'checker_external_payment_lookup_errors{{provider="{r["provider"]}",environment="{r["environment"]}"}} {r["n"]}')
    result.append('# TYPE checker_external_payment_known_fees gauge')
    for r in fees: result.append(f'checker_external_payment_known_fees{{provider="{r["provider"]}",environment="{r["environment"]}",currency="{r["currency"]}"}} {r["n"]}')
    result.append('# TYPE checker_external_payment_unknown_fee_receipts gauge')
    for r in missing: result.append(f'checker_external_payment_unknown_fee_receipts{{provider="{r["provider"]}",environment="{r["environment"]}"}} {r["n"]}')
    return '\n'.join(result)+'\n'
