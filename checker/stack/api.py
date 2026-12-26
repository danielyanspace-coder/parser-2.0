from contextlib import asynccontextmanager
from fastapi import FastAPI,Request,HTTPException
from .runtime import resources

@asynccontextmanager
async def lifespan(app):
    app.state.store,app.state.redis,app.state.streams,app.state.controls=resources()
    try: yield
    finally: await app.state.redis.aclose(); await app.state.store.close()

app=FastAPI(title='Private fixture QA health',lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
@app.get('/health')
async def health(request:Request):
    s=request.app.state
    if not await s.controls.permit('ip',request.client.host if request.client else 'unknown',limit=30): raise HTTPException(429,'rate limited')
    await s.redis.ping(); await s.store.settings()
    return {'status':'ok','mode':'fixture-only'}

@app.get('/metrics')
async def metrics(request:Request):
    s=request.app.state
    if not await s.controls.permit('ip',request.client.host if request.client else 'unknown',limit=30): raise HTTPException(429,'rate limited')
    await s.streams.setup()
    return {'db':await s.store.metrics(),'stream':await s.streams.metrics()}
