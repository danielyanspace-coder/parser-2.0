import os
import secrets
from pathlib import Path
from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from store import Store

class Change(BaseModel):
    status: str
    reason: str = Field(min_length=1, max_length=250)

def create_app(store: Store, token: str):
    if len(token) < 32:
        raise ValueError("ADMIN_TOKEN must contain at least 32 characters")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    def authorize(auth):
        if not auth or not secrets.compare_digest(auth, "Bearer "+token):
            raise HTTPException(401, "Unauthorized")
    @app.middleware("http")
    async def headers(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
        return response
    @app.get("/health")
    def health():
        if not store.health():
            raise HTTPException(503)
        return {"ok": True}
    @app.get("/", response_class=HTMLResponse)
    def homepage():
        return Path(__file__).with_name("admin.html").read_text()
    @app.get("/admin.js")
    def script():
        from fastapi.responses import Response
        return Response(Path(__file__).with_name("admin.js").read_text(), media_type="application/javascript")
    @app.get("/admin.css")
    def style():
        from fastapi.responses import Response
        return Response(Path(__file__).with_name("admin.css").read_text(), media_type="text/css")
    @app.get("/api/reports")
    def reports(authorization: str | None=Header(default=None), status: str | None=None, limit: int=Query(100, ge=1, le=100), offset: int=Query(0, ge=0)):
        authorize(authorization)
        try:
            return store.list(status,limit,offset)
        except ValueError:
            raise HTTPException(422,"invalid status")
    @app.patch("/api/reports/{report_id}")
    def change(report_id: int, data: Change, authorization: str | None=Header(default=None)):
        authorize(authorization)
        try:
            return {"changed": store.change(report_id,data.status,data.reason)}
        except KeyError:
            raise HTTPException(404,"not found")
        except ValueError:
            raise HTTPException(422,"invalid change")
    return app

def factory():
    return create_app(Store(os.environ.get("DB_PATH","data/reports.db"),os.environ["REPORT_SECRET"]),os.environ["ADMIN_TOKEN"])
