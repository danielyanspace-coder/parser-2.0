from contextlib import asynccontextmanager
from fastapi import FastAPI,Request,HTTPException,Response
from fastapi.staticfiles import StaticFiles
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pathlib import Path
from .admin.auth import AdminConfig,Auth
from .admin.routes import router as admin_router
from .runtime import resources
from .telemetry import collect,prometheus
from .payments.routes import router as payment_router
from .payments.config import build_service
from .payments.base import PaymentError
from .payments.reporting import prometheus_counts

@asynccontextmanager
async def lifespan(app):
    app.state.store,app.state.redis,app.state.streams,app.state.controls=resources()
    app.state.payments=None; app.state.payments_config_error=False
    try:
        async def alert():
            from .telemetry import Alert
            # Admin monitor owns Telegram credentials; API only writes aggregate notice to PG.
            from .telemetry import LocalSink
            # This callback is reported by the periodic monitor too; no token in API.
            await LocalSink(app.state.redis,app.state.streams.prefix).send(Alert('ledger_mismatch','critical','External receipt reconciliation requires review.'))
        try: app.state.payments=await build_service(app.state.store,alert=alert)
        except PaymentError:
            app.state.payments_config_error=True
            import logging
            logging.getLogger('fixture-monitor').warning('External payment configuration disabled; check local settings')
        cfg=AdminConfig.from_env()
        app.state.admin=Auth(app.state.store,app.state.redis,cfg) if cfg else None
        yield
    finally:
        if app.state.payments: await app.state.payments.close()
        await app.state.redis.aclose(); await app.state.store.close()

app=FastAPI(title='Private fixture QA health',lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
@app.exception_handler(RequestValidationError)
async def private_validation_error(request,exc):
    # Validation must not echo submitted values (including credentials).
    return JSONResponse({'detail':'invalid request'},status_code=422)

@app.get('/health')
async def health(request:Request):
    s=request.app.state
    if not await s.controls.permit('ip',request.client.host if request.client else 'unknown',limit=30): raise HTTPException(429,'rate limited')
    await s.redis.ping(); await s.store.settings()
    return {'status':'ok','mode':'fixture-only'}

@app.get('/metrics')
async def metrics(request:Request):
    s=request.app.state
    return Response(prometheus(await collect(s.store,s.redis,s.streams))+await prometheus_counts(s.store),media_type='text/plain; version=0.0.4')

@app.get('/metrics/json')
async def metrics_json(request:Request):
    s=request.app.state
    return await collect(s.store,s.redis,s.streams)

app.include_router(admin_router)
app.include_router(payment_router)

@app.middleware('http')
async def private_headers(request,call_next):
    response=await call_next(request)
    response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'"
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['X-Frame-Options']='DENY'
    response.headers['Referrer-Policy']='no-referrer'
    if request.url.path.startswith('/admin/api'): response.headers['Cache-Control']='no-store'
    return response

frontend=Path(__file__).parent/'admin/frontend/dist'
if frontend.is_dir(): app.mount('/admin-ui',StaticFiles(directory=frontend,html=True),name='fixture-admin-ui')
