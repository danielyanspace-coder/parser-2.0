"""Signature-authenticated callback endpoints; no public invoice creation or money transfer."""
from fastapi import APIRouter,Request,HTTPException
from .base import PaymentError

router=APIRouter(prefix='/payments',tags=['external-payment-webhooks'])
MAX_BODY=65536


async def read_body(request):
    body=bytearray()
    async for chunk in request.stream():
        if len(body)+len(chunk)>MAX_BODY: raise HTTPException(413,'request too large')
        body.extend(chunk)
    return bytes(body)


async def handle(request,name):
    service=getattr(request.app.state,'payments',None)
    if service is None or name not in service.providers:
        raise HTTPException(404,'payment provider disabled')
    provider=service.provider(name)
    raw=await read_body(request)
    if not await provider.verify_webhook(raw,dict(request.headers)):
        raise HTTPException(400,'invalid webhook signature')
    try:
        ref=provider.webhook_reference(raw)
    except PaymentError:
        raise HTTPException(400,'invalid webhook payload') from None
    if ref is None: return {'ok':True}
    try:
        outcome=await service.refresh(name,*ref)
    except PaymentError:
        raise HTTPException(503,'payment lookup unavailable') from None
    if outcome=='not_ready': raise HTTPException(503,'invoice not registered yet')
    # Never reveal order existence or receipt details to external callback caller.
    return {'ok':True}


@router.post('/cryptobot/webhook')
async def cryptobot_webhook(request:Request):
    return await handle(request,'cryptobot')


@router.post('/heleket/webhook')
async def heleket_webhook(request:Request):
    return await handle(request,'heleket')
